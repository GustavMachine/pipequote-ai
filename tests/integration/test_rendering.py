"""El XLSX y el PDF dicen lo mismo que la cotización guardada."""

import re
import sqlite3
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from pipequote.contracts import PricedQuote
from pipequote.infrastructure.rendering.pdf import render_pdf
from pipequote.infrastructure.rendering.xlsx import render_xlsx
from pipequote.services.demo import main, quote_s01
from pipequote.services.quotes import export_quote

MARK = "BORRADOR – NO VÁLIDO COMO OFERTA"


@pytest.fixture
def quote(catalog_db: sqlite3.Connection, tmp_path: Path) -> PricedQuote:
    return quote_s01(catalog_db, tmp_path).quote.priced


def pdf_text(content: bytes) -> str:
    pages = [page.extract_text() for page in PdfReader(BytesIO(content)).pages]
    return "\n".join(pages).replace("\u00a0", " ")


def sheet_cells(content: bytes) -> list[tuple[object, str]]:
    sheet = load_workbook(BytesIO(content)).worksheets[0]
    return [(c.value, c.data_type) for row in sheet.iter_rows() for c in row if c.value is not None]


def with_text(quote: PricedQuote, text: str) -> PricedQuote:
    line = quote.lines[0].model_copy(update={"description": text, "note": text})
    return quote.model_copy(update={"lines": [line, *quote.lines[1:]]})


def test_both_files_show_the_stored_amounts(quote: PricedQuote) -> None:
    text = pdf_text(render_pdf(quote, None))
    numbers = [value for value, kind in sheet_cells(render_xlsx(quote, None)) if kind == "n"]
    amounts = [line.net_minor for line in quote.lines if line.net_minor]
    amounts += [quote.subtotal_minor, quote.taxable_minor, quote.tax.tax_minor, quote.total_minor]
    for minor in amounts:
        assert f"{minor / 100:,.2f}".replace(",", " ") in text
        assert pytest.approx(minor / 100) in numbers
    assert "TOTAL USD" in text


def test_excluded_line_and_substitution_are_visible(quote: PricedQuote) -> None:
    text = pdf_text(render_pdf(quote, None)).replace("\n", " ")
    cells = " ".join(str(value) for value, _ in sheet_cells(render_xlsx(quote, None)))
    for expected in ("Pendiente: material del trim", "No cotizado", "pedido STD, ofrecido SCH 40"):
        assert expected in " ".join(text.split())
        assert expected in cells


def test_only_invalid_documents_carry_the_mark(quote: PricedQuote) -> None:
    for mark, is_marked in ((MARK, True), (None, False)):
        assert ("BORRADOR" in pdf_text(render_pdf(quote, mark))) is is_marked
        values = [value for value, _ in sheet_cells(render_xlsx(quote, mark))]
        assert (MARK in values) is is_marked


def test_customer_text_is_never_interpreted(quote: PricedQuote) -> None:
    formula = with_text(quote, '=HYPERLINK("http://x.example","clic")')
    cells = sheet_cells(render_xlsx(formula, None))
    assert {kind for value, kind in cells if str(value).startswith("=")} == {"s"}
    markup = with_text(quote, '<img src="C:/no-existe.png"/> <b>A & B</b> \x07 ≥ 4″')
    assert "<b>A & B</b>" in " ".join(pdf_text(render_pdf(markup, None)).split())
    render_xlsx(markup, None)


def test_spreadsheet_marks_its_styles_as_applied(quote: PricedQuote) -> None:
    """Sin estas marcas, Excel muestra 0.05 en vez de 5 % y omite colores y bordes."""
    with ZipFile(BytesIO(render_xlsx(quote, None))) as book:
        styles = book.read("xl/styles.xml").decode()
    cell_formats = re.findall(r"<xf [^>]*>", styles.split("<cellXfs")[1].split("</cellXfs>")[0])
    for attribute, flag in (
        ("numFmtId", "applyNumberFormat"),
        ("fillId", "applyFill"),
        ("borderId", "applyBorder"),
    ):
        styled = [xf for xf in cell_formats if f'{attribute}="0"' not in xf]
        assert styled
        assert all(f'{flag}="1"' in xf for xf in styled)


def test_pdf_is_reproducible_and_splits_into_pages(quote: PricedQuote) -> None:
    assert render_pdf(quote, None) == render_pdf(quote, None)
    long = quote.model_copy(update={"lines": [*quote.lines] * 30})
    pages = PdfReader(BytesIO(render_pdf(long, MARK))).pages
    assert len(pages) > 2
    assert all("Lo que ofrecemos" in page.extract_text() for page in pages[:-1])


def test_file_name_tells_the_status(catalog_db: sqlite3.Connection, tmp_path: Path) -> None:
    quote_id = quote_s01(catalog_db, tmp_path).quote.quote_id
    names = {path.name for path in export_quote(catalog_db, quote_id, tmp_path / "salida")}
    assert names == {"DEMO-2026-0001-v1.xlsx", "DEMO-2026-0001-v1.pdf"}
    catalog_db.execute("UPDATE quote SET status = 'SUPERSEDED'")
    _, pdf = export_quote(catalog_db, quote_id, tmp_path)
    assert pdf.name == "DEMO-2026-0001-v1-VERSIÓN-REEMPLAZADA.pdf"


def test_demo_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path)]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_customer_text_sits_next_to_ours(quote: PricedQuote) -> None:
    line = quote.lines[0].model_copy(update={"customer_description": "Texto del cliente"})
    priced = quote.model_copy(update={"lines": [line, *quote.lines[1:]]})
    sheet = load_workbook(BytesIO(render_xlsx(priced, None))).worksheets[0]
    header = next(
        row for row in sheet.iter_rows(values_only=True) if "Lo que pidió el cliente" in row
    )
    row = next(r for r in sheet.iter_rows(values_only=True) if r[0] == line.line_no)
    assert row[header.index("Lo que pidió el cliente")] == "Texto del cliente"
    assert row[header.index("Lo que ofrecemos")].startswith(line.description)
    assert "Texto del cliente" in pdf_text(render_pdf(priced, None))
