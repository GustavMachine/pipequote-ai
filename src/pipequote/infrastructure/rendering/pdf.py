"""Cotización en PDF."""

from html import escape
from io import BytesIO

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import QuoteLineStatus
from pipequote.contracts.quoting import PricedLine
from pipequote.domain.display import show_money, show_percent, show_scaled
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

_INK, _GREY, _RULE = HexColor("#1F3A4D"), HexColor("#666666"), HexColor("#C9D3DA")
_ALERT = HexColor("#B3261E")
_MARGIN = 18 * mm
_WIDTH = A4[0] - 2 * _MARGIN
_COLUMN_WIDTHS = [w * mm for w in (9, 36, 44, 15, 11, 19, 12, 22)]

_BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=11.5)
_NUMBER = ParagraphStyle("number", parent=_BODY, alignment=TA_RIGHT)
_NOTE = ParagraphStyle("note", parent=_BODY, fontSize=8, leading=10, textColor=_GREY)
_TITLE = ParagraphStyle(
    "title", parent=_BODY, fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=_INK
)
_ISSUER = ParagraphStyle("issuer", parent=_TITLE, fontSize=12, leading=15)
_MARK = ParagraphStyle("mark", parent=_BODY, fontName="Helvetica-Bold", textColor=_ALERT)
_HEAD = ParagraphStyle("head", parent=_BODY, fontName="Helvetica-Bold", textColor=white)
_HEAD_NUMBER = ParagraphStyle("head_number", parent=_HEAD, alignment=TA_RIGHT)
_TOTAL = ParagraphStyle(
    "total", parent=_NUMBER, fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=_INK
)

# La fuente estándar no tiene estos signos, frecuentes en medidas.
_REPLACEMENTS = str.maketrans({"″": '"', "′": "'", "−": "-", "≤": "<=", "≥": ">=", "⌀": "Ø"})


def render_pdf(quote: PricedQuote, mark: str | None) -> bytes:
    """Mismo contenido, mismos bytes: el archivo no incluye la hora de generación.

    `mark` es el aviso de los documentos que no son una oferta vigente.
    """
    title = f"Cotización {quote.quote_number} · versión {quote.quote_version}"
    output = BytesIO()
    document = BaseDocTemplate(
        output,
        pagesize=A4,
        title=title,
        author=quote.issuer.name if quote.issuer else "PipeQuote AI",
        invariant=1,
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
    )
    frame = Frame(
        _MARGIN, 20 * mm, _WIDTH, A4[1] - 38 * mm, leftPadding=0, rightPadding=0, id="body"
    )

    def decorate(canvas: Canvas, _: BaseDocTemplate) -> None:
        _decorate(canvas, title, mark)

    document.addPageTemplates([PageTemplate(frames=[frame], onPage=decorate)])
    document.build(_story(quote, title, mark))
    return output.getvalue()


def _decorate(canvas: Canvas, title: str, mark: str | None) -> None:
    """Pie en todas las páginas y, si corresponde, marca de agua."""
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(_GREY)
    canvas.drawString(_MARGIN, 11 * mm, title)
    canvas.drawRightString(A4[0] - _MARGIN, 11 * mm, f"Página {canvas.getPageNumber()}")
    if mark is not None:
        canvas.translate(A4[0] / 2, A4[1] / 2)
        canvas.rotate(52)
        canvas.setFillColor(_ALERT, alpha=0.12)
        canvas.setFont("Helvetica-Bold", 74)
        canvas.drawCentredString(0, 0, mark.split(" – ")[0].split()[-1])
    canvas.restoreState()


def _story(quote: PricedQuote, title: str, mark: str | None) -> list[Flowable]:
    story: list[Flowable] = []
    if quote.issuer is not None:
        story.append(_paragraph(quote.issuer.name, _ISSUER))
        story += [_paragraph(text, _NOTE) for text in issuer_lines(quote)]
        story += [Spacer(0, 3 * mm), HRFlowable(width="100%", thickness=0.8, color=_RULE)]
        story.append(Spacer(0, 4 * mm))
    story.append(_paragraph(title, _TITLE))
    if mark is not None:
        story.append(_paragraph(mark, _MARK))
    if quote.is_synthetic:
        story.append(_paragraph(SYNTHETIC_NOTICE, _NOTE))
    story.append(Spacer(0, 5 * mm))
    header = Table(
        [[_paragraph(k, _NOTE), _paragraph(v, _BODY)] for k, v in header_rows(quote)],
        colWidths=[32 * mm, _WIDTH - 32 * mm],
        style=TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), *_tight(1.5)]),
    )
    story += [header, Spacer(0, 6 * mm), _lines_table(quote), Spacer(0, 4 * mm)]
    story.append(KeepTogether([_totals_table(quote)]))
    story.append(Spacer(0, 7 * mm))
    notes: list[Flowable] = [_paragraph(text, _NOTE) for text in (*CONDITIONS, tax_note(quote))]
    story.append(KeepTogether(notes))
    return story


def _lines_table(quote: PricedQuote) -> Table:
    numeric = {"Cantidad", "P. unitario", "Dcto.", "Importe"}
    heading = [_paragraph(name, _HEAD_NUMBER if name in numeric else _HEAD) for name in COLUMNS]
    return Table(
        [heading, *(_line_cells(line) for line in quote.lines)],
        colWidths=_COLUMN_WIDTHS,
        repeatRows=1,
        style=TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _INK),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 1), (-1, -1), 0.5, _RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                *_tight(4),
            ]
        ),
    )


def _line_cells(line: PricedLine) -> list[Flowable | list[Flowable] | str]:
    description: list[Flowable] = [_paragraph(line.description, _BODY)]
    if line.note:
        description.append(_paragraph(line.note, _NOTE))
    quantity = show_scaled(line.quantity_e3, 3, 0) if line.quantity_e3 else ""
    cells: list[Flowable | list[Flowable] | str] = [
        _paragraph(str(line.line_no), _BODY),
        _paragraph(line.customer_description or "", _BODY),
        description,
        _paragraph(quantity, _NUMBER),
        _paragraph(uom_label(line.uom), _BODY),
    ]
    if line.status is QuoteLineStatus.NOT_QUOTED:
        return [*cells, "", "", _paragraph(NOT_QUOTED, _NUMBER)]
    discount = show_percent(line.discount_bp) if line.discount_bp else "–"
    return [
        *cells,
        _paragraph(show_scaled(line.unit_price_e4 or 0, 4, 2), _NUMBER),
        _paragraph(discount, _NUMBER),
        _paragraph(show_money(line.net_minor or 0), _NUMBER),
    ]


def _totals_table(quote: PricedQuote) -> Table:
    rows = []
    for total in total_rows(quote):
        sign = "-" if total.amount_minor < 0 else ""
        style = _TOTAL if total.is_final else _NUMBER
        amount = sign + show_money(abs(total.amount_minor))
        rows.append([_paragraph(total.label, style), _paragraph(amount, style)])
    return Table(
        rows,
        colWidths=[55 * mm, 34 * mm],
        hAlign="RIGHT",
        style=TableStyle([("LINEABOVE", (0, -1), (-1, -1), 1, _INK), *_tight(2)]),
    )


def _tight(points: float) -> list[tuple[str, tuple[int, int], tuple[int, int], float]]:
    return [
        ("TOPPADDING", (0, 0), (-1, -1), points),
        ("BOTTOMPADDING", (0, 0), (-1, -1), points),
    ]


def _paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    """Escapa el texto: el marcado de ReportLab podría cargar archivos con `<img>`."""
    printable = text.translate(_REPLACEMENTS).encode("cp1252", "replace").decode("cp1252")
    return Paragraph(escape(printable).replace("\n", "<br/>"), style)
