from datetime import datetime
import base64
import io
from app.auth.gmail_service import gmail_service
from app.data.data import SenderManager
from app.models.gmail_messages import Message, MessagePart
import re


def _walk_parts(part: MessagePart):
    yield part
    for child in part.get("parts", []) or []:
        yield from _walk_parts(child)


def _is_pdf_part(part: MessagePart) -> bool:
    filename = (part.get("filename") or "").lower()
    mime = (part.get("mimeType") or "").lower()
    return mime == "application/pdf" or filename.endswith(".pdf")


def describe_parts(message: Message) -> str:
    """Short MIME outline of an email (types and file names only), for diagnostics."""
    items = []
    for part in _walk_parts(message["payload"]):  # type: ignore[arg-type]
        name = part.get("filename") or ""
        items.append(f"{part.get('mimeType')}{' ' + name if name else ''}")
    return "; ".join(items)


def find_pdfs(message: Message) -> list[tuple[str, bytes]]:
    """
    All PDF attachments of an email, also inside nested multiparts and when the sender labels
    them application/octet-stream but the file name ends with .pdf. Returns (filename, bytes).
    """
    result: list[tuple[str, bytes]] = []

    for part in _walk_parts(message["payload"]):  # type: ignore[arg-type]
        if not _is_pdf_part(part):
            continue

        body = part.get("body", {}) or {}
        data = body.get("data")
        if data is None and body.get("attachmentId"):
            data = gmail_service.users().messages().attachments().get(
                userId='me', messageId=message["id"], id=body["attachmentId"]
            ).execute()["data"]
        if data is None:
            continue

        content = base64.urlsafe_b64decode(data)
        if content.lstrip()[:4] != b"%PDF":
            continue  # named .pdf but not really a PDF
        result.append((part.get("filename") or "invoice.pdf", content))

    return result


# words that mark a "download the invoice" link/button in the email (href or the visible text)
_LINK_WORDS = ("pdf", "download", "изтегл", "свал", "фактур", "faktur", "invoice", "document", "документ")


def _decode_part(part: MessagePart) -> str:
    data = (part.get("body", {}) or {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data)
    for encoding in ("utf-8", "windows-1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def find_invoice_links(message: Message) -> list[tuple[str, str]]:
    """(url, visible text) of the links in the email that look like an invoice download button."""
    from bs4 import BeautifulSoup

    links: list[tuple[str, str]] = []
    for part in _walk_parts(message["payload"]):  # type: ignore[arg-type]
        mime = (part.get("mimeType") or "").lower()
        if mime == "text/html":
            soup = BeautifulSoup(_decode_part(part), "html.parser")
            for a in soup.find_all("a", href=True):
                links.append((str(a["href"]).strip(), a.get_text(" ", strip=True)))
        elif mime == "text/plain":
            links.extend((url, "") for url in re.findall(r"https?://[^\s<>\"')]+", _decode_part(part)))

    seen: set[str] = set()
    result = []
    for url, label in links:
        if not url.lower().startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        if any(w in f"{url} {label}".lower() for w in _LINK_WORDS):
            result.append((url, label))
    return result


def download_pdf_links(message: Message, max_links: int = 10) -> tuple[list[tuple[str, bytes]], list[str]]:
    """
    Follows the invoice download links/buttons of the email and keeps the responses that are PDFs.
    Returns (pdfs, notes) where notes say what each tried link returned (host and result only).
    """
    import requests
    from urllib.parse import unquote, urlparse

    pdfs: list[tuple[str, bytes]] = []
    notes: list[str] = []
    for url, label in find_invoice_links(message)[:max_links]:
        host = urlparse(url).netloc
        try:
            response = requests.get(url, timeout=30, allow_redirects=True,
                                    headers={"User-Agent": "Mozilla/5.0 (invoice-automation)"})
        except requests.RequestException as e:
            notes.append(f"{host} '{label}': {type(e).__name__}")
            continue
        content_type = response.headers.get("Content-Type", "")
        if response.ok and response.content.lstrip()[:4] == b"%PDF":
            disposition = response.headers.get("Content-Disposition", "")
            match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disposition)
            name = unquote(match.group(1)) if match else (urlparse(response.url).path.rsplit("/", 1)[-1] or "invoice.pdf")
            pdfs.append((name if name.lower().endswith(".pdf") else f"{name}.pdf", response.content))
            notes.append(f"{host} '{label}': PDF")
        else:
            notes.append(f"{host} '{label}': HTTP {response.status_code} {content_type.split(';')[0]}")
    return pdfs, notes


def convert_to_pdf(message: Message) -> bytes | None:
    """First PDF attachment of the email (kept for older callers)."""
    pdfs = find_pdfs(message)
    return pdfs[0][1] if pdfs else None


def bytes_to_text(content: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        full_text = ""
        for page in pdf.pages:
            full_text += page.extract_text() or ""

    return full_text


def extract_invoice_data(pdf_bytes: bytes):
    """
        Extracts the needed data from the invoice
    """
    # 1. Convert the pdf bytes into text, so we can extract the data with regex (InvoiceRecord)

    full_text = bytes_to_text(pdf_bytes)

    match_object = re.search("ФАКТУРА №: ([0-9]+)", full_text, flags=re.U)

    if match_object is None:
        raise Exception()

    invoice_id = match_object.group(1)

    match_object = re.search("Дата на данъчно събитие: ([0-9]{2}.[0-9]{2}.[0-9]{4})", full_text, flags=re.U)

    if match_object is None:
        raise Exception()

    timestamp = datetime.strptime(match_object.group(1), '%d.%m.%Y')


    match_object = re.search("Обща стойност на услугите ([0-9]+.[0-9]+) €", full_text, flags=re.U)

    if match_object is None:
        raise Exception()

    price = float(match_object.group(1))

    return invoice_id, timestamp, price


def format_email_body(timestamp: datetime, sender_name: str) -> str:    
    days_in_bulgarian = {1: 'януари', 2: 'февруари', 3: 'март', 4: 'април', 5: 'май', 6: 'юни', 7: 'юли', 8: 'август', 9: 'септември', 10: 'октомври', 11: 'ноември', 12: 'декември'}

    return f"Здрасти,\n\tТова са фактурите от {sender_name} за месец {days_in_bulgarian[int(datetime.strftime(timestamp, '%m'))]}"