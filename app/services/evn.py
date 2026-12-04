from datetime import datetime

from app.config import settings
from app.data.data import SenderManager, create_invoice_record, get_invoice_ids
from app.models.clients import get_client
from app.services.extract_invoices import fetch_new_evn_invoices
from app.services.gmail import send_invoices_email

# EVN invoices don't come by email, so they get a fixed pseudo sender record
EVN_SENDER_EMAIL = "evn@efaktura.bg"
EVN_SENDER_NAME = "ЕВН"

MONTHS_BG = {1: 'януари', 2: 'февруари', 3: 'март', 4: 'април', 5: 'май', 6: 'юни', 7: 'юли',
             8: 'август', 9: 'септември', 10: 'октомври', 11: 'ноември', 12: 'декември'}


def format_evn_email_body(invoices) -> str:
    lines = [f"  - № {inv.number} от {inv.doc_date:%d.%m.%Y}, {inv.amount:.2f}" for inv in invoices]
    months = sorted({inv.doc_date.month for inv in invoices})
    month_names = ", ".join(MONTHS_BG[m] for m in months)
    return "Здрасти,\n\tТова са фактурите от ЕВН за месец " + month_names + ":\n" + "\n".join(lines)


def process_evn_invoices() -> dict:
    """
    Downloads this month's new EVN invoices from efaktura.bg (delivered since EVN_START_DATE and
    not processed yet), creates ONE Gmail draft (or email, if
    SEND_EMAILS=true) with all of them attached, then stores them in the database so they
    are never picked up twice.
    """
    new_invoices = fetch_new_evn_invoices(known_numbers=get_invoice_ids(), since=settings.evn_start_date)

    if not new_invoices:
        return {"new_invoices": 0}

    sender = SenderManager.determine_sender(EVN_SENDER_EMAIL) or SenderManager.create_sender(EVN_SENDER_EMAIL, EVN_SENDER_NAME)

    body = format_evn_email_body([inv for inv, _ in new_invoices])
    attachments = [(f"EVN-{inv.number}.pdf", pdf) for inv, pdf in new_invoices]

    message_id = send_invoices_email(body, attachments, client=get_client(-1))
    if message_id is None:
        raise RuntimeError("Could not create the Gmail draft for the EVN invoices")

    for inv, pdf in new_invoices:
        create_invoice_record(
            id=inv.number,
            sender_id=sender.id, # type: ignore -> always set for records loaded from the database
            email_id=f"efaktura:{inv.doc_id}",
            invoice_file=pdf,
            timestamp=inv.doc_date,
            price=inv.amount,
        )

    return {
        "new_invoices": len(new_invoices),
        "numbers": [inv.number for inv, _ in new_invoices],
        "gmail_id": message_id,
        "processed_at": datetime.now().isoformat(),
    }
