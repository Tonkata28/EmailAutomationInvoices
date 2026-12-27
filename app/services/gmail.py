import base64
from email.message import EmailMessage, MIMEPart
from googleapiclient.errors import HttpError
from app.auth.gmail_service import gmail_service
from app.config import settings
from app.errors.error_codes import ErrorSpec
from app.models.clients import ClientConfig
from app.models.gmail_messages import Message, MessagePart
from app.services.handle_invoice_data import bytes_to_text


def send_email(message_body: str, invoice_pdf: bytes, client: ClientConfig) -> str | None:
    """Single invoice from an email (kept for the email flow)."""
    return send_invoices_email(message_body, [("alianto-invoice.pdf", invoice_pdf)], client)


def send_invoices_email(message_body: str, attachments: list[tuple[str, bytes]], client: ClientConfig) -> str | None:
    """
    Prepares the invoice email to the accountant. By default (SEND_EMAILS=false) it only creates
    a Gmail DRAFT and nothing is sent. Returns the draft/message id, or None on failure.
    """
    try:
        message = EmailMessage()

        message.set_content(message_body)

        message["To"] = client.accountant_email
        message["From"] = client.gmail
        message["Subject"] = f"Фактури {client.firm_name}"
        for filename, pdf in attachments:
            message.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename)

        # encoded message
        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode() # POSSIBLE PROBLEM!

        # pylint: disable=E1101
        if not settings.send_emails:
            draft = (
                gmail_service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": encoded_message}})
                .execute()
            )
            print(f'Draft created (not sent), id: {draft["id"]}')
            return draft["id"]

        send_message = (
            gmail_service.users()
            .messages()
            .send(userId="me", body={"raw": encoded_message})
            .execute()
        )
        print(f'Email sent, id: {send_message["id"]}')
        return send_message["id"]

    except HttpError as error:
        print(f"An error occurred: {error}")
        return None


def _find_text_part(part: MessagePart) -> MessagePart | None:
    """First text/plain part with data, searching nested multiparts."""
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return part
    for child in part.get("parts", []) or []:
        found = _find_text_part(child)
        if found is not None:
            return found
    return None


def get_email_text(message: Message) -> str | ErrorSpec:
    """
    Text of the email body. Some senders put a PDF in the body part itself, so a body that starts
    with %PDF is read with the PDF reader; any normal text body is just decoded as text
    (reading a plain-text body as a PDF used to crash with "No /Root object").
    """
    try:
        body_part = _find_text_part(message["payload"])  # type: ignore[arg-type]
        if body_part is None:
            return ErrorSpec(code=200, message="No email body found!")

        raw = base64.urlsafe_b64decode(str(body_part["body"]["data"]))
    except (KeyError, ValueError) as e:
        print(f"Exception raised: {e} (possibly wrong format detected)")
        return ErrorSpec(code=200, message="Invalid e-mail format detected!")

    if raw.lstrip().startswith(b"%PDF"):
        return bytes_to_text(raw)

    for encoding in ("utf-8", "windows-1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
