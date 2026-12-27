from app.config import settings
from app.data.data import SenderManager, create_invoice_record, get_invoice_ids
from app.services.extract_invoices import EVN_ISSUER, EfakturaClient, fetch_new_evn_invoices
from app.services.bundle import try_send_bundle

# EVN invoices don't come by email, so they get a fixed pseudo sender record
EVN_SENDER_EMAIL = "evn@efaktura.bg"
EVN_SENDER_NAME = "ЕВН"

def process_evn_invoices(bundle: bool = True) -> dict:
    """
    Downloads this month's new EVN invoices from efaktura.bg (delivered since START_DATE and
    not processed yet) and stores them. Then (unless bundle=False) tries the monthly bundle: if
    Виваком and ВиК are already collected too, this creates the one draft for the accountant.
    """
    new_invoices = fetch_new_evn_invoices(known_numbers=get_invoice_ids(), since=settings.start_date)

    if new_invoices:
        sender = SenderManager.determine_sender(EVN_SENDER_EMAIL) or SenderManager.create_sender(EVN_SENDER_EMAIL, EVN_SENDER_NAME)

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
        "new_invoices": [inv.number for inv, _ in new_invoices],
        "bundle": try_send_bundle() if bundle else None,
    }


def evn_overview(limit: int = 6) -> list[dict]:
    """Latest EVN invoices on efaktura.bg and whether the app already has them (for diagnostics)."""
    client = EfakturaClient(settings.evn_username or settings.gmail, settings.pass_evn or "")
    client.login()
    known = get_invoice_ids()
    all_rows = client.list_invoices()
    rows = [inv for inv in all_rows if EVN_ISSUER in inv.issuer]
    if not rows:
        # nothing matched "ЕВН": show which issuers are there, so the filter can be fixed
        return [{"no_EVN_issuer_found": True, "issuers_on_page": sorted({inv.issuer for inv in all_rows})}]
    rows.sort(key=lambda inv: inv.sent_date, reverse=True)
    return [
        {
            "number": inv.number,
            "delivered": f"{inv.sent_date:%d.%m.%Y}",
            "stored_in_app": inv.number in known,
            "before_START_DATE": inv.sent_date.date() < settings.start_date,
        }
        for inv in rows[:limit]
    ]
