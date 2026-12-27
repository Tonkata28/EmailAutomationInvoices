"""
End-to-end month simulation with a fake Gmail and a fake efaktura.bg, on a temporary SQLite database.

Covers: old emails before START_DATE are ignored, ВиК PDFs nested / sent as octet-stream,
the draft waits for all three providers, repeated runs don't duplicate anything, and the
next month starts empty.
"""
import base64
import sys
import types
from datetime import datetime

import pytest

class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


_store: dict[str, dict] = {}   # message id -> Gmail message
_att: dict[str, str] = {}      # attachment id -> base64 data


class FakeGmail:
    """Just enough of the Gmail API (users().messages().attachments()) for the invoice flow."""

    def users(self):
        return self

    def messages(self):
        return self

    def attachments(self):
        return self

    def get(self, userId, id, messageId=None, **kw):
        return _Exec({"data": _att[id]}) if messageId is not None else _Exec(_store[id])

    def list(self, userId, labelIds, maxResults):
        newest = sorted(_store, key=lambda m: _store[m]["internalDate"], reverse=True)
        return _Exec({"messages": [{"id": i} for i in newest[:maxResults]]})


fake_gmail = FakeGmail()
module = types.ModuleType("app.auth.gmail_service")
module.gmail_service = fake_gmail
sys.modules["app.auth.gmail_service"] = module

from app.data.data import create_db_and_tables  # noqa: E402
import app.routers.emails as emails  # noqa: E402
import app.services.bundle as bundle  # noqa: E402
import app.services.evn as evn  # noqa: E402
from app.services.extract_invoices import EfakturaInvoice  # noqa: E402

PDF = b"%PDF-1.4 fake invoice"
b64 = lambda data: base64.urlsafe_b64encode(data).decode()  # noqa: E731


def ms(day: str) -> str:
    return str(int(datetime.strptime(day, "%Y-%m-%d").timestamp() * 1000))


def add_email(msg_id: str, sender: str, day: str, parts: list[dict]):
    _store[msg_id] = {
        "id": msg_id, "internalDate": ms(day),
        "payload": {"mimeType": "multipart/mixed", "headers": [{"name": "From", "value": sender}],
                    "body": {}, "parts": parts},
    }


def text_part(text: str) -> dict:
    return {"mimeType": "text/plain", "filename": "", "body": {"data": b64(text.encode())}}


def pdf_part(att_id: str, name: str, mime: str = "application/pdf") -> dict:
    _att[att_id] = b64(PDF + att_id.encode())
    return {"mimeType": mime, "filename": name, "body": {"attachmentId": att_id}}


def html_part(html: str) -> dict:
    return {"mimeType": "text/html", "filename": "", "body": {"data": b64(html.encode())}}


class FakeResponse:
    def __init__(self, content: bytes, content_type: str, status: int = 200, name: str = ""):
        self.content, self.status_code, self.ok = content, status, status < 400
        self.url = "https://portal.example/doc"
        self.headers = {"Content-Type": content_type}
        if name:
            self.headers["Content-Disposition"] = f'attachment; filename="{name}"'


# fake web: the ВиК "Изтегли" button returns a PDF, other links return HTML pages
web = {
    "https://portal.example/download?id=7": FakeResponse(PDF + b"vik-link", "application/pdf", name="vik_7.pdf"),
    "https://portal.example/login": FakeResponse(b"<html>login</html>", "text/html"),
}

drafts: list[dict] = []
evn_site: list[tuple[EfakturaInvoice, bytes]] = []


@pytest.fixture(autouse=True, scope="module")
def setup():
    create_db_and_tables()
    bundle.send_invoices_email = lambda body, attachments, client: drafts.append(
        {"body": body, "files": [f for f, _ in attachments]}) or f"draft-{len(drafts)}"
    # Vivacom PDFs: number/date/amount come from the PDF text
    emails.extract_invoice_data = lambda pdf: (pdf.decode()[-6:], datetime(2027, 1, 5), 30.0) \
        if b"viva" in pdf else (_ for _ in ()).throw(ValueError("unknown layout"))

    def fake_fetch(known_numbers, since):
        return [(inv, pdf) for inv, pdf in evn_site if inv.number not in known_numbers and inv.sent_date.date() >= since]
    evn.fetch_new_evn_invoices = fake_fetch
    emails.evn_overview = lambda: []  # diagnostics only, would log in to the real site
    import requests
    requests.get = lambda url, **kw: web.get(url) or FakeResponse(b"", "text/html", status=404)
    yield


def evn_invoice(number: str, day: str) -> tuple[EfakturaInvoice, bytes]:
    d = datetime.strptime(day, "%Y-%m-%d")
    return EfakturaInvoice(doc_id=number, number=number, issuer="ЕВН България Електроснабдяване ЕАД",
                           sent_date=d, doc_date=d, amount=40.0, status="Получена"), PDF


def run(msg_id: str) -> str:
    return emails.process_message(msg_id)


def test_full_month():
    # old emails (October-December) must be ignored, even when re-checked by Recover
    add_email("old-viva", "Vivacom <noreply@vivacom.bg>", "2026-11-20", [text_part("Фактура"), pdf_part("a0viva01", "f.pdf")])
    add_email("old-vik", "fakturi@vik.bg", "2026-12-10", [text_part("Фактура"), pdf_part("a0vik", "f.pdf")])
    assert run("old-viva").startswith("before START_DATE")
    assert run("old-vik").startswith("before START_DATE")
    # "check only" looks at old emails too, but stores nothing
    assert emails.process_message("old-vik", check_only=True).startswith("check only: 1 PDF attached (f.pdf), received 10.12.2026 is before")
    assert bundle.bundle_status()["collected"]["vik"] == []
    evn_site.append(evn_invoice("1800000100", "2026-12-06"))  # December EVN, sent by hand

    # January: ВиК first, PDF nested and labelled octet-stream
    add_email("vik-jan", "ВиК <fakturi@vik.bg>", "2027-01-08", [
        {"mimeType": "multipart/alternative", "filename": "", "body": {}, "parts": [text_part("Фактура")]},
        {"mimeType": "multipart/mixed", "filename": "", "body": {}, "parts": [
            pdf_part("a1vik", "Faktura_123.PDF", mime="application/octet-stream")]},
    ])
    assert run("vik-jan") == "processed"
    assert not drafts
    assert "ВиК (1 от 2)" in bundle.bundle_status()["missing"]

    # second ВиК invoice: no attachment, only a download button in the HTML body
    add_email("vik-jan-2", "fakturi@vik.bg", "2027-01-08", [
        text_part("Вашата фактура"),
        html_part('<p>Фактура</p><a href="https://portal.example/login">Вход</a>'
                  '<a href="https://portal.example/download?id=7">Изтегли фактурата</a>'),
    ])
    assert run("vik-jan-2") == "processed"

    # efaktura notification: EVN January invoice; Vivacom still missing -> no draft yet
    evn_site.append(evn_invoice("1800000200", "2027-01-06"))
    add_email("evn-jan", "notify@efaktura.bg", "2027-01-06", [text_part("Нова фактура")])
    assert "1800000200" in run("evn-jan")
    assert not drafts
    assert bundle.bundle_status()["missing"] == ["Виваком"]

    # Recover pressed twice before Vivacom: nothing duplicated, still no draft
    for _ in range(2):
        r = emails.recover_recent_emails(count=20, x_cron_secret="secret")
        assert r["status"]["missing"] == ["Виваком"]
        assert r["evn_new_invoices"] == []
    assert not drafts

    # Vivacom arrives (via the normal Pub/Sub path) -> exactly one draft with all three
    add_email("viva-jan", "Vivacom <noreply@vivacom.bg>", "2027-01-20", [text_part("Фактура"), pdf_part("a1viva01", "v.pdf")])
    assert run("viva-jan") == "processed"
    result = bundle.try_send_bundle()
    assert result["bundled"] is True
    assert len(drafts) == 1
    assert sorted(f.split("-")[0] for f in drafts[0]["files"]) == ["EVN", "VIK", "VIK", "VIVACOM"]
    assert "1800000100" not in str(drafts[0])  # December EVN never included

    # repeated runs after the draft: nothing new, no second draft
    assert run("viva-jan") == "already processed"
    assert bundle.try_send_bundle()["bundled"] is False
    emails.recover_recent_emails(count=20, x_cron_secret="secret")
    assert len(drafts) == 1


def test_no_pdf_reports_parts_and_links():
    add_email("vik-link", "fakturi@vik.bg", "2027-02-08", [html_part('<a href="https://portal.example/login">Изтегли фактура</a>')])
    status = run("vik-link")
    assert status.startswith("no pdf found (parts: multipart/mixed; text/html")
    assert "portal.example 'Изтегли фактура': HTTP 200 text/html" in status
