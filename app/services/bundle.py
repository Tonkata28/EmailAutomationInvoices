"""
Monthly bundle for the accountant.

Invoices are only collected (stored in the database) when they arrive. As soon as there is at least
one not-yet-sent invoice from EVERY provider (Виваком, ВиК, ЕВН), ONE Gmail draft (or email, if
SEND_EMAILS=true) is created with all of them, and they are marked as bundled. "Every provider"
means as many invoices as it sends per month (EXPECTED_INVOICES, e.g. ВиК 8, ЕВН 2).

If a provider is late, nothing happens until it arrives. If it doesn't arrive at all, the
deadline job (bundle-deadline.yml, on the 25th) calls this with force=True and the draft is made
with whatever was collected; the body says which provider is missing.
"""
from datetime import datetime

from app.config import settings
from app.data.data import Sender, get_unbundled_invoices, mark_bundled
from app.models.clients import get_client
from app.services.gmail import send_invoices_email

# provider key -> (display name, words that identify the sender by email address or name)
PROVIDERS: dict[str, tuple[str, list[str]]] = {
    "vivacom": ("Виваком", ["vivacom", "виваком"]),
    "vik": ("ВиК", ["vik", "вик"]),
    "evn": ("ЕВН", ["evn", "евн"]),
}

# exact sender addresses (checked first)
PROVIDER_EMAILS: dict[str, str] = {
    "noreply@vivacom.bg": "vivacom",
    "fakturi@vik.bg": "vik",
    "evn@efaktura.bg": "evn",     # pseudo sender used for invoices downloaded from efaktura.bg
    "notify@efaktura.bg": "evn",
}

MONTHS_BG = {1: 'януари', 2: 'февруари', 3: 'март', 4: 'април', 5: 'май', 6: 'юни', 7: 'юли',
             8: 'август', 9: 'септември', 10: 'октомври', 11: 'ноември', 12: 'декември'}


def provider_for(sender: Sender) -> str | None:
    exact = PROVIDER_EMAILS.get(sender.email.lower())
    if exact:
        return exact

    haystack = f"{sender.email} {sender.name}".lower()
    for key, (_, words) in PROVIDERS.items():
        if any(w in haystack for w in words):
            return key
    return None


def bundle_status() -> dict:
    """Which providers already have invoices waiting for this month's email."""
    collected: dict[str, list[str]] = {key: [] for key in PROVIDERS}
    other: list[str] = []

    for invoice, sender in get_unbundled_invoices():
        key = provider_for(sender)
        if key is None:
            other.append(invoice.invoice_id)
        else:
            collected[key].append(invoice.invoice_id)

    # a provider is complete when it has as many invoices as it sends per month (EXPECTED_INVOICES)
    missing = []
    for key, ids in collected.items():
        expected = max(1, settings.expected_invoices.get(key, 1))
        if len(ids) < expected:
            name = PROVIDERS[key][0]
            missing.append(name if expected == 1 else f"{name} ({len(ids)} от {expected})")
    return {"collected": collected, "other": other, "missing": missing}


def format_bundle_body(groups: dict[str, list], missing: list[str]) -> str:
    month = MONTHS_BG[datetime.now().month]
    lines = [f"Здрасти,\n\tТова са фактурите за месец {month}:\n"]

    for key, invoices in groups.items():
        if not invoices:
            continue
        lines.append(f"{PROVIDERS[key][0] if key in PROVIDERS else 'Други'}:")
        for inv in invoices:
            amount = f", {inv.price:.2f}" if inv.price is not None else ""
            number = "" if inv.invoice_id.startswith("email-") else f"№ {inv.invoice_id} "
            lines.append(f"  - {number}от {inv.timestamp:%d.%m.%Y}{amount}")
        lines.append("")

    if missing:
        lines.append("Още не са пристигнали фактурите от: " + ", ".join(missing) + ". Ще ги пратя отделно.")

    return "\n".join(lines)


def try_send_bundle(force: bool = False) -> dict:
    """
    Creates the monthly draft if every provider has at least one waiting invoice
    (or force=True and there is anything at all). Safe to call any number of times.
    """
    rows = get_unbundled_invoices()
    status = bundle_status()

    if not rows:
        return {"bundled": False, "reason": "nothing collected", **status}

    if status["missing"] and not force:
        return {"bundled": False, "reason": "waiting for: " + ", ".join(status["missing"]), **status}

    groups: dict[str, list] = {key: [] for key in PROVIDERS}
    groups["other"] = []
    attachments: list[tuple[str, bytes]] = []

    for invoice, sender in rows:
        key = provider_for(sender) or "other"
        groups[key].append(invoice)
        attachments.append((f"{key.upper()}-{invoice.invoice_id.removeprefix('email-')}.pdf", invoice.invoice_file))

    message_id = send_invoices_email(format_bundle_body(groups, status["missing"]), attachments, client=get_client(-1))
    if message_id is None:
        raise RuntimeError("Could not create the monthly Gmail draft")

    mark_bundled([invoice.invoice_id for invoice, _ in rows])

    return {"bundled": True, "gmail_id": message_id, "invoices": len(rows), **status}
