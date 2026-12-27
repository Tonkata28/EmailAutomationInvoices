from datetime import datetime
from email.utils import parseaddr
import json
import base64

import secrets

from fastapi import APIRouter, Header, HTTPException, status
from googleapiclient.errors import HttpError

from app.errors.error_codes import ErrorSpec
from app.models.gmail_messages import Message
from app.models.subscription import SubscriptionRequest
from app.services.gmail import get_email_text
from app.services.handle_invoice_data import describe_parts, download_pdf_links, extract_invoice_data, find_pdfs
from app.services.bundle import PROVIDER_EMAILS, bundle_status, try_send_bundle
from app.services.evn import evn_overview, process_evn_invoices
from app.auth.gmail_service import gmail_service
from app.data.data import SenderManager, create_invoice_record, get_invoice_ids, invoice_exists_for_email
from app.services.state import StateManager
from app.adapters.ai_model import model
from app.config import settings

router = APIRouter(prefix="/api/v1/invoices", tags=["invoices"])


def list_added_message_ids(start_history_id: str) -> tuple[list[str], str | None]:
    """
    Returns the ids of all messages added to the invoice label since start_history_id
    (all history pages, all entries) and the mailbox's latest historyId.
    """
    message_ids: list[str] = []
    latest_history_id: str | None = None
    page_token: str | None = None

    while True:
        updates = gmail_service.users().history().list(
            userId='me',
            startHistoryId=start_history_id,
            labelId=settings.gmail_label_id,
            historyTypes=["messageAdded"],
            pageToken=page_token,
        ).execute()

        latest_history_id = updates.get("historyId", latest_history_id)

        for h in updates.get("history", []):
            for added in h.get("messagesAdded", []):
                msg_id = added["message"]["id"]
                if msg_id not in message_ids:
                    message_ids.append(msg_id)

        page_token = updates.get("nextPageToken")
        if not page_token:
            break

    return message_ids, latest_history_id


def is_invoice_email(email_text: str, sender_email: str, sender_name: str):
    """
    Returns the sender record if the email regards an invoice, otherwise None.
    Known senders are checked by their keywords (no LLM call); unknown ones are checked by the LLM
    and saved together with the keywords it suggests.
    """
    sender = SenderManager.determine_sender(sender_email)

    if sender_email.lower() in PROVIDER_EMAILS:
        # Виваком / ВиК: the Gmail filter and the exact address are enough, no LLM needed
        return sender or SenderManager.create_sender(sender_email, sender_name)

    if sender is None:
        model_response = model.extract_keywords(email_text)

        if model_response is None or not model_response.is_invoice:
            return None

        return SenderManager.create_sender(sender_email, sender_name, model_response.keywords or None)

    keywords = sender.keywords

    if not keywords:
        # sender has no boilerplate keywords, so the LLM has to decide every time
        return sender if model.determine_email(email_text).is_invoice else None

    if all(k.word in email_text for k in keywords):
        return sender

    # somehow has gone through the gmail filter and is from this sender, but doesn't match the sender's keywords:
    # either the sender changed their template or the keywords picked by the LLM were not right -> ask the LLM
    model_response = model.extract_keywords(email_text)

    if model_response is None or not model_response.is_invoice:
        return None

    return sender


def process_message(msg_id: str, bundle: bool = True, check_only: bool = False) -> str:
    """
    Processes one Gmail message. Returns a short status for logging.
    bundle=False: an efaktura notification only stores the EVN invoices and never makes the draft.
    check_only=True: only reports what would be stored (also for emails before START_DATE);
    nothing is written to the database and efaktura.bg is not contacted.
    """

    if invoice_exists_for_email(msg_id) and not check_only:
        return "already processed"

    message_added: Message = gmail_service.users().messages().get(userId='me', id=msg_id).execute()

    # Keep in mind there must be a sender since, well, this is an email, it's impossible to not have this header in the payload
    sender_header = next(header["value"] for header in message_added["payload"]["headers"] if header['name'] == "From")
    sender_name, sender_email = parseaddr(sender_header)

    if not sender_email:
        return "invalid sender"

    # emails received before START_DATE belong to months that were handled by hand
    received = datetime.fromtimestamp(int(message_added.get("internalDate", "0")) / 1000)
    before_start = received.date() < settings.start_date
    if before_start and not check_only:
        return f"before START_DATE (received {received:%d.%m.%Y})"

    if sender_email.lower().endswith("@efaktura.bg"):
        if check_only:
            return "efaktura notification (EVN is checked separately)"
        # efaktura.bg only notifies that a new invoice is waiting (no PDF in the email):
        # download it right away instead of waiting for the daily check
        result = process_evn_invoices(bundle=bundle)
        return f"efaktura notification, new EVN invoices: {result['new_invoices']}"

    if sender_email.lower() in PROVIDER_EMAILS:
        # Виваком / ВиК: known by the exact address, no need to read the body or ask the LLM
        sender = is_invoice_email("", sender_email, sender_name or sender_email)
    else:
        email_text = get_email_text(message_added)
        if isinstance(email_text, ErrorSpec):
            return email_text.message
        sender = is_invoice_email(email_text, sender_email, sender_name or sender_email)

    if sender is None:
        return "not an invoice"

    pdfs = find_pdfs(message_added)
    link_notes: list[str] = []
    if not pdfs:
        # ВиК (and sometimes others) send a "download" button instead of an attachment
        pdfs, link_notes = download_pdf_links(message_added)
    if not pdfs:
        # shows the attachment types/names and the tried links so a new sender format can be supported
        return f"no pdf found (parts: {describe_parts(message_added)}; links: {link_notes or 'none'})"

    if check_only:
        source = "via link" if link_notes else "attached"
        old = f", received {received:%d.%m.%Y} is before START_DATE" if before_start else ""
        return f"check only: {len(pdfs)} PDF {source} ({', '.join(name for name, _ in pdfs)}){old}"

    known_ids = get_invoice_ids()
    stored = []
    for n, (filename, file_pdf) in enumerate(pdfs, start=1):
        try:
            invoice_id, timestamp, price = extract_invoice_data(file_pdf)
        except Exception:
            # the regexes know the Vivacom format; for other layouts (e.g. ВиК) keep the PDF anyway,
            # it still goes to the accountant, just without number/amount in the email text
            suffix = f"-{n}" if len(pdfs) > 1 else ""
            invoice_id, timestamp, price = f"email-{msg_id}{suffix}", received, None

        if invoice_id in known_ids:
            continue  # the same invoice came again in another email

        # the invoice is only collected here; the one monthly draft is made in try_send_bundle()
        create_invoice_record(
            id=invoice_id,
            sender_id=sender.id, # type: ignore -> always set for records loaded from the database
            email_id=message_added["id"],
            invoice_file=file_pdf,
            timestamp=timestamp,
            price=price
        )
        known_ids.add(invoice_id)
        stored.append(invoice_id)

    if not stored:
        return "duplicate invoice"

    print(f"Invoices recorded: {stored}")
    return "processed"


@router.post(
        "/email",
        status_code=status.HTTP_201_CREATED
    )
def categorize_email(
    request: SubscriptionRequest,
):
    # Pub/Sub push: any 2xx response acknowledges the notification, anything else makes Pub/Sub retry it
    data = json.loads(base64.b64decode(request.message.data))
    notification_history_id = str(data["historyId"])

    start_history_id = StateManager.get_history_id()

    if start_history_id is None:
        # no cursor yet (e.g. watch() was never called on this database): start from this notification
        StateManager.set_history_id(notification_history_id)
        return {"message": "Cursor initialized"}

    try:
        message_ids, latest_history_id = list_added_message_ids(start_history_id)
    except HttpError as e:
        if e.resp.status == 404:
            # the stored historyId is too old (Gmail keeps about a week of history): reset the cursor
            print("Stored historyId is too old, resetting the cursor")
            StateManager.set_history_id(notification_history_id)
            return {"message": "Cursor reset"}
        raise

    results = {}
    for msg_id in message_ids:
        try:
            results[msg_id] = process_message(msg_id)
        except Exception as e:
            # one broken email must not block all the next ones
            print(f"Failed processing message {msg_id}: {e}")
            results[msg_id] = f"error: {e}"

    print(results)

    # move the cursor forward only after everything up to now has been looked at
    StateManager.set_history_id(latest_history_id or notification_history_id)

    bundle = try_send_bundle() if "processed" in results.values() else None

    return {
        "message": "Succesfully received notification",
        "results": results,
        "bundle": bundle,
    }


@router.post("/reprocess/{msg_id}")
def reprocess_email(msg_id: str, bundle: bool = False, x_cron_secret: str | None = Header(default=None)):
    """
    Runs one Gmail message through the invoice flow again, e.g. after it failed (the Pub/Sub cursor
    has already moved past it). Does not make the monthly draft unless bundle=true.
    """
    if x_cron_secret is None or not secrets.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    result = process_message(msg_id, bundle=False)
    return {
        "result": result,
        "bundle": try_send_bundle() if bundle and result == "processed" else None,
    }


@router.post("/recover")
def recover_recent_emails(count: int = 10, check_only: bool = False, x_cron_secret: str | None = Header(default=None)):
    """
    Recovery after a failure: runs the last `count` emails with the invoice label through the flow
    again (already stored ones are skipped) and checks efaktura.bg for EVN once.
    Never makes the monthly draft. Returns per-email statuses and which providers are collected.
    check_only=true: stores nothing, also looks at emails before START_DATE (to test the PDF finding).
    """
    if x_cron_secret is None or not secrets.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    count = max(1, min(count, 50))
    listed = gmail_service.users().messages().list(
        userId='me', labelIds=[settings.gmail_label_id], maxResults=count
    ).execute()

    results: dict[str, str] = {}
    for item in listed.get("messages", []):
        msg_id = item["id"]
        try:
            # efaktura notifications are covered by the single EVN check below
            meta = gmail_service.users().messages().get(
                userId='me', id=msg_id, format="metadata", metadataHeaders=["From"]
            ).execute()
            sender = parseaddr(next((h["value"] for h in meta["payload"]["headers"] if h["name"] == "From"), ""))[1]
            if sender.lower().endswith("@efaktura.bg"):
                results[f"{msg_id} ({sender})"] = "efaktura notification, see evn"
                continue
            results[f"{msg_id} ({sender})"] = process_message(msg_id, bundle=False, check_only=check_only)
        except Exception as e:
            print(f"Failed processing message {msg_id}: {e}")
            results[msg_id] = f"error: {e}"

    try:
        evn = "skipped (check only)" if check_only else process_evn_invoices(bundle=False)["new_invoices"]
    except Exception as e:
        print(f"EVN check failed: {e}")
        evn = f"error: {e}"

    try:
        evn_seen = evn_overview()
    except Exception as e:
        evn_seen = f"error: {e}"

    print(results)
    return {"emails": results, "evn_new_invoices": evn, "evn_on_efaktura": evn_seen, "status": bundle_status()}
