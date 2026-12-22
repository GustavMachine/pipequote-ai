"""Cotización en Excel.

Usa XlsxWriter y no openpyxl: Excel 16.0.14131 ignora los rellenos, bordes y formatos numéricos
que escribe openpyxl 3.1.5, porque este no marca los estilos como aplicados.
"""

import re
from datetime import datetime, time
from io import BytesIO

import xlsxwriter

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import QuoteLineStatus
from pipequote.infrastructure.rendering.layout import (
    COLUMNS,
    CONDITIONS,
    NOT_QUOTED,
    SYNTHETIC_NOTICE,
    header_rows,
    issuer_lines,
    tax_note,
    total_rows,
    uom_label,
)

_WIDTHS = (6, 34, 46, 11, 7, 14, 9, 15)
_NUMERIC = {3, 5, 6, 7}
_LAST = len(COLUMNS) - 1
_INK, _GREY, _RULE, _ALERT = "#1F3A4D", "#666666", "#C9D3DA", "#B3261E"
_MONEY = "#,##0.00"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def render_xlsx(quote: PricedQuote, mark: str | None) -> bytes:
    """`mark` es el aviso de los documentos que no son una oferta vigente."""
    output = BytesIO()
    book = xlsxwriter.Workbook(output, {"in_memory": True})
    sheet = book.add_worksheet("Cotización")
    title = f"Cotización {quote.quote_number} · versión {quote.quote_version}"
    author = quote.issuer.name if quote.issuer else "PipeQuote AI"
    issued = datetime.combine(quote.issue_date, time.min)
    book.set_properties({"title": title, "author": author, "created": issued})

    def text(row: int, column: int, value: str, **style: object) -> None:
        """Escribe siempre texto: un valor que empieza con «=» no se ejecuta como fórmula."""
        sheet.write_string(row, column, _CONTROL.sub("", value), book.add_format(style))

    def number(row: int, column: int, value: int | None, scale: int, **style: object) -> None:
        """Escribe un entero escalado como número. Excel guarda 15 cifras significativas."""
        cell_format = book.add_format({"align": "right", **style})
        if value is None:
            sheet.write_blank(row, column, None, cell_format)
        else:
            sheet.write_number(row, column, value / 10**scale, cell_format)

    for column, width in enumerate(_WIDTHS):
        sheet.set_column(column, column, width)
    row = 0
    if quote.issuer is not None:
        text(row, 0, quote.issuer.name, bold=True, font_size=12, font_color=_INK)
        for value in issuer_lines(quote):
            row += 1
            text(row, 0, value, font_color=_GREY)
        row += 2
    text(row, 0, title, bold=True, font_size=16, font_color=_INK)
    if mark is not None:
        row += 1
        text(row, 0, mark, bold=True, font_color=_ALERT)
    if quote.is_synthetic:
        row += 1
        text(row, 0, SYNTHETIC_NOTICE, font_color=_GREY)
    row += 1
    for label, value in header_rows(quote):
        row += 1
        text(row, 0, f"{label}: {value}")

    row += 2
    sheet.freeze_panes(row + 1, 0)
    sheet.repeat_rows(row)
    for column, name in enumerate(COLUMNS):
        align = "right" if column in _NUMERIC else "left"
        text(row, column, name, bold=True, font_color="#FFFFFF", bg_color=_INK, align=align)

    for line in quote.lines:
        row += 1
        is_quoted = line.status is QuoteLineStatus.QUOTED
        style: dict[str, object] = {"valign": "top", "bottom": 1, "bottom_color": _RULE}
        if not is_quoted:
            style |= {"font_color": "#777777", "italic": True}
        description = line.description + (f"\n{line.note}" if line.note else "")
        is_whole = line.quantity_e3 is None or line.quantity_e3 % 1000 == 0
        quantity_format = "#,##0" if is_whole else "#,##0.0##"
        discount_format = "0%" if line.discount_bp % 100 == 0 else "0.00%"
        number(row, 0, line.line_no, 0, **style | {"align": "left"})
        text(row, 1, line.customer_description or "", text_wrap=True, **style)
        text(row, 2, description, text_wrap=True, **style)
        number(row, 3, line.quantity_e3, 3, num_format=quantity_format, **style)
        text(row, 4, uom_label(line.uom), **style)
        number(row, 5, line.unit_price_e4, 4, num_format="#,##0.00##", **style)
        discount = line.discount_bp if is_quoted else None
        number(row, 6, discount, 4, num_format=discount_format, **style)
        if is_quoted:
            number(row, 7, line.net_minor, 2, num_format=_MONEY, **style)
        else:
            text(row, 7, NOT_QUOTED, align="right", **style)

    row += 1
    for total in total_rows(quote):
        row += 1
        emphasis: dict[str, object] = {}
        if total.is_final:
            emphasis = {"bold": True, "font_size": 13, "font_color": _INK}
        text(row, 5, total.label, **emphasis)
        number(row, 7, total.amount_minor, 2, num_format=_MONEY, **emphasis)

    row += 1
    small = book.add_format(
        {"font_size": 9, "font_color": _GREY, "text_wrap": True, "valign": "top"}
    )
    for condition in (*CONDITIONS, tax_note(quote)):
        row += 1
        sheet.merge_range(row, 0, row, _LAST, condition, small)
        sheet.set_row(row, 26 if len(condition) > 130 else 13)

    sheet.hide_gridlines(2)
    sheet.set_portrait()
    sheet.set_paper(9)  # A4
    sheet.fit_to_pages(1, 0)
    book.close()
    return output.getvalue()
