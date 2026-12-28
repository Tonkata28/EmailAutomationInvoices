"""Parser test for the efaktura.bg invoices table (structure copied from the real page, numbers are fake)."""
from datetime import datetime

from app.services.extract_invoices import parse_invoice_list

ROW = """<tr class="dgItem">
  <td><input type="checkbox" value="{doc}§{num}§6§31/10/2026" name="chk">&nbsp;</td>
  <td><a href="javascript: invoicePreviewPDF('{doc}')" title="PDF"><img src="img/invoicePreviewPDF.png"></a>&nbsp;</td>
  <td align="right">&nbsp;</td>
  <td>06/11/2026&nbsp;</td>
  <td>{issuer}&nbsp;</td>
  <td>ФИРМА ЕООД&nbsp;</td>
  <td>{num}&nbsp;</td>
  <td>31/10/2026&nbsp;</td>
  <td>18/11/2026&nbsp;</td>
  <td>Фактура&nbsp;</td>
<td class="alnr">{amount}</td>
  <td><span><img src="./img/view.gif"></span><span>Получена</span><span></span>&nbsp;</td>
</tr>"""

HEADER = "<tr><th>&nbsp;</th><th>&nbsp;</th><th>&nbsp;</th><th>Дата на изпр.</th><th>Издател</th><th>Получател</th><th>№</th><th>Дата док.</th><th>Срок за пл.</th><th>Вид</th><th>Сума</th><th>Състояние</th></tr>"


def make_page(*rows: str) -> str:
    return f"<html><body><table>{HEADER}{''.join(rows)}</table></body></html>"


def test_parses_rows():
    html = make_page(
        ROW.format(doc="111", num="1800000001", issuer="ЕВН България Електроснабдяване ЕАД", amount="8.16"),
        ROW.format(doc="222", num="1800000002", issuer="Друг доставчик АД", amount="1 234,50"),
    )

    invoices = parse_invoice_list(html)

    assert [i.doc_id for i in invoices] == ["111", "222"]
    first = invoices[0]
    assert first.number == "1800000001"
    assert first.issuer == "ЕВН България Електроснабдяване ЕАД"
    assert first.doc_date == datetime(2026, 10, 31)
    assert first.sent_date == datetime(2026, 11, 6)
    assert first.amount == 8.16
    assert first.status == "Получена"
    assert first.pdf_url == "https://efaktura.bg/invoice/111/111.pdf"
    assert invoices[1].amount == 1234.50


def test_login_page_has_no_rows():
    assert parse_invoice_list('<form><input id="login_username"></form>') == []


def test_maintenance_page_is_reported():
    import pytest
    from app.services.extract_invoices import EfakturaClient, EfakturaError

    class Resp:
        content = "<html><head><meta charset='utf-8'><title>БОРИКА – Профилактика / Maintenance</title></head></html>".encode()
        encoding = None

        @property
        def text(self):
            return self.content.decode(self.encoding)

    with pytest.raises(EfakturaError, match="профилактика"):
        EfakturaClient._text(Resp())
