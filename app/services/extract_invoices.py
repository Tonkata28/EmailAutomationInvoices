"""
EVN invoices from efaktura.bg.

efaktura.bg is a plain server-rendered PHP site, so no browser (Playwright) is needed:
1. POST the login form to /index.php (session cookie)
2. GET /main.php?page=invPrevRecipient - the "Получател -> Фактури" table, newest first, 20 per page
3. every row has a checkbox  value="<doc id>§<invoice number>§<type>§<doc date>"
4. the PDF of a row is at /invoice/<doc id>/<doc id>.pdf

Only GET requests are made after the login, nothing is accepted, paid or changed in the account.
"""
from dataclasses import dataclass
from datetime import date, datetime

import requests
from bs4 import BeautifulSoup

from app.config import settings

BASE_URL = "https://efaktura.bg"
ENCODING = "windows-1251"
EVN_ISSUER = "ЕВН"


class EfakturaError(Exception):
    pass


@dataclass
class EfakturaInvoice:
    doc_id: str           # internal efaktura id, used for the PDF url
    number: str           # invoice number, e.g. 1804983790
    issuer: str
    sent_date: datetime   # "Дата на изпр." - when efaktura.bg delivered it
    doc_date: datetime    # "Дата док."
    amount: float         # "Сума"
    status: str           # "Състояние", e.g. "Получена"

    @property
    def pdf_url(self) -> str:
        return f"{BASE_URL}/invoice/{self.doc_id}/{self.doc_id}.pdf"


def _parse_amount(text: str) -> float:
    return float(text.replace("\xa0", "").replace(" ", "").replace(",", "."))


def parse_invoice_list(html: str) -> list[EfakturaInvoice]:
    """Parses the invoices table of main.php?page=invPrevRecipient."""
    soup = BeautifulSoup(html, "html.parser")
    invoices: list[EfakturaInvoice] = []

    for chk in soup.select('input[name="chk"]'):
        row = chk.find_parent("tr")
        if row is None:
            continue

        doc_id, number, _type, doc_date = (str(chk.get("value", "")).split("§") + ["", "", "", ""])[:4]
        cells = [td.get_text(" ", strip=True) for td in row.find_all("td", recursive=False)]

        # columns: [chk, icons, flags, Дата на изпр., Издател, Получател, №, Дата док., Срок за пл., Вид, Сума, Състояние]
        if len(cells) < 12 or not doc_id:
            continue

        invoices.append(EfakturaInvoice(
            doc_id=doc_id,
            number=number or cells[6],
            issuer=cells[4],
            sent_date=datetime.strptime(cells[3], "%d/%m/%Y"),
            doc_date=datetime.strptime(doc_date or cells[7], "%d/%m/%Y"),
            amount=_parse_amount(cells[10]),
            status=cells[11],
        ))

    return invoices


class EfakturaClient:

    def __init__(self, username: str, password: str):
        self.username = username
        self.password = password
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "Mozilla/5.0 (invoice-automation)"

    @staticmethod
    def _text(response: requests.Response) -> str:
        # the site is windows-1251, but some pages (e.g. the maintenance page) are UTF-8
        head = response.content[:2048].lower()
        response.encoding = "utf-8" if b"utf-8" in head else ENCODING
        html = response.text
        if "Maintenance" in html[:3000] or "Профилактика" in html[:3000]:
            raise EfakturaError("efaktura.bg е в профилактика (maintenance) в момента, опитай по-късно")
        return html

    def _get_html(self, path: str) -> str:
        response = self.session.get(f"{BASE_URL}/{path}", timeout=30)
        response.raise_for_status()
        return self._text(response)

    def login(self) -> None:
        page = self.session.get(f"{BASE_URL}/index.php", timeout=30)  # initial session cookie
        page_html = self._text(page)

        # send the login form as the browser does: its hidden fields and submit button too
        data: dict[str, str] = {}
        action = "index.php"
        soup = BeautifulSoup(page_html, "html.parser")
        field = soup.find("input", attrs={"name": "login_username"})
        form = field.find_parent("form") if field else None
        if form is not None:
            action = str(form.get("action") or action)
            for inp in form.find_all("input"):
                name = inp.get("name")
                kind = (inp.get("type") or "text").lower()
                if name and kind in ("hidden", "submit") and name not in data:
                    data[str(name)] = str(inp.get("value", ""))
        data.update({"login_username": self.username, "login_password": self.password})

        url = action if action.startswith("http") else f"{BASE_URL}/{action.lstrip('/')}"
        response = self.session.post(url, data=data, timeout=30)
        response.raise_for_status()

    def list_invoices(self) -> list[EfakturaInvoice]:
        """Newest 20 received documents (first page of the table)."""
        html = self._get_html("main.php?page=invPrevRecipient")

        if 'id="login_username"' in html:
            raise EfakturaError("Login to efaktura.bg failed (check EVN_USERNAME / GMAIL and PASS_EVN)")

        invoices = parse_invoice_list(html)
        if not invoices:
            # a real account always has received invoices, so an empty table means the page changed
            # or we are not on the invoices page; say what we got (no personal data)
            soup = BeautifulSoup(html, "html.parser")
            title = soup.title.get_text(strip=True) if soup.title else "?"
            raise EfakturaError(
                f"No invoices found on efaktura.bg (page title: {title!r}, "
                f"checkboxes: {len(soup.select('input[name=chk]'))}, size: {len(html)} chars)"
            )

        return invoices

    def download_pdf(self, invoice: EfakturaInvoice) -> bytes:
        response = self.session.get(invoice.pdf_url, timeout=60)
        response.raise_for_status()

        if not response.content.startswith(b"%PDF"):
            raise EfakturaError(f"efaktura.bg did not return a PDF for invoice {invoice.number}")

        return response.content


def fetch_new_evn_invoices(known_numbers: set[str], since: date) -> list[tuple[EfakturaInvoice, bytes]]:
    """
    Logs in to efaktura.bg and downloads the EVN invoices delivered on or after `since`
    that are not in known_numbers yet. Everything delivered before `since` counts as
    already handled (sent to the accountant by hand).
    """
    if not settings.pass_evn:
        raise EfakturaError("PASS_EVN is not set")

    client = EfakturaClient(settings.evn_username or settings.gmail, settings.pass_evn)
    client.login()

    result: list[tuple[EfakturaInvoice, bytes]] = []

    for invoice in client.list_invoices():
        if EVN_ISSUER not in invoice.issuer:
            continue
        if invoice.number in known_numbers or invoice.sent_date.date() < since:
            continue

        result.append((invoice, client.download_pdf(invoice)))

    return result
