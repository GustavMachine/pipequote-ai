"""PDF digitales: filas de tabla y párrafos, con sus coordenadas. No hace OCR.

Las coordenadas van en puntos desde la esquina superior izquierda: x0, arriba, x1, abajo.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.page import Page
from pdfplumber.table import Table
from pdfplumber.utils.exceptions import PdfminerException

from pipequote.contracts.enums import ExceptionCode, ParseStatus
from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawBlock,
    RawWarning,
    UnreadableFileError,
    at_page,
    clean,
)
from pipequote.infrastructure.documents.limits import MAX_PAGES, SCANNED_AREA
from pipequote.infrastructure.documents.tables import TableText

type _Box = tuple[float, float, float, float]

# Un hueco mayor que este múltiplo de la altura de la letra separa columnas, no palabras.
_COLUMN_GAP = 2.0
# Líneas más próximas que este múltiplo pertenecen al mismo párrafo.
_LINE_GAP = 0.6
_UNREAD_ANNOTATIONS = {"Widget", "FreeText", "Text", "Stamp"}


@dataclass(frozen=True)
class _Word:
    text: str
    box: _Box

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


@dataclass(frozen=True)
class _Piece:
    """Un párrafo o una fila de tabla, antes de numerarlo."""

    box: _Box
    text: str
    is_row: bool = False


def read_pdf(content: bytes) -> ParsedFile:
    try:
        document = pdfplumber.open(BytesIO(content))
    except PdfminerException as error:
        if any(isinstance(cause, PDFPasswordIncorrect) for cause in error.args):
            raise UnreadableFileError("el PDF tiene contraseña") from error
        raise
    with document:
        count = len(document.pages)
        if count > MAX_PAGES:
            raise UnreadableFileError(f"supera el límite de {MAX_PAGES} páginas")
        blocks, warnings, with_images = list[RawBlock](), list[RawWarning](), list[str]()
        tables = _TableSeries()
        for page_no, original in enumerate(document.pages, start=1):
            page = original.dedupe_chars()  # algunos programas imitan la negrita repitiendo letras
            pieces = _read_page(page, tables)
            blocks += [
                RawBlock(f"P{page_no}-B{n:02d}", at_page(page_no, piece.box), piece.text)
                for n, piece in enumerate(pieces, start=1)
            ]
            if problems := _unread_content(page, pieces):
                detail = f"página {page_no}: {'; '.join(problems)}"
                warning = RawWarning(ExceptionCode.PAGE_WITHOUT_TEXT, detail, at_page(page_no))
                warnings.append(warning)
            elif page.images:
                with_images.append(str(page_no))
            original.close()
    status = ParseStatus.PARTIAL if warnings else ParseStatus.OK
    if with_images:
        detail = f"hay imágenes que no se leen en las páginas {', '.join(with_images)}"
        warnings.append(RawWarning(ExceptionCode.DOCUMENT_NOTICE, detail))
    return ParsedFile(status, count, blocks, warnings)


def _unread_content(page: Page, pieces: list[_Piece]) -> list[str]:
    """Motivos por los que el texto obtenido puede no ser todo lo que se ve en la página."""
    problems = []
    if not pieces:
        problems.append("no tiene texto que se pueda leer")
    elif any("(cid:" in piece.text for piece in pieces):
        problems.append("usa una fuente que no permite recuperar el texto")
    if pieces and any(_visible_area(page, image) >= SCANNED_AREA for image in page.images):
        problems.append("una imagen ocupa gran parte y puede contener texto")
    kinds = {_name(annotation["data"].get("Subtype")) for annotation in page.annots}
    if kinds & _UNREAD_ANNOTATIONS:
        problems.append("tiene campos de formulario o notas que no se leen")
    return problems


def _name(value: object) -> str:
    """Nombre de un objeto PDF, que pdfminer entrega como literal o como texto."""
    return str(getattr(value, "name", value))


def _visible_area(page: Page, image: dict[str, Any]) -> float:
    """Parte de la página que ocupa una imagen."""
    x0, top, x1, bottom = page.bbox
    width = min(image["x1"], x1) - max(image["x0"], x0)
    height = min(image["bottom"], bottom) - max(image["top"], top)
    return float(max(width, 0) * max(height, 0) / ((x1 - x0) * (bottom - top)))


# Tablas -----------------------------------------------------------------------------------------


class _TableSeries:
    """Recuerda el encabezado de una tabla que sigue en la página siguiente."""

    def __init__(self) -> None:
        self._text = TableText()
        self._width = 0
        self._reaches_next_page = False

    def start(self, width: int, *, is_first: bool) -> TableText:
        if not (is_first and self._reaches_next_page and width == self._width):
            self._text = TableText()
        self._width = width
        return self._text

    def end_page(self, *, has_tables: bool) -> None:
        self._reaches_next_page = has_tables


def _read_page(page: Page, series: _TableSeries) -> list[_Piece]:
    words = [
        _Word(word["text"], (word["x0"], word["top"], word["x1"], word["bottom"]))
        for word in page.extract_words()
        if word["text"].strip()
    ]
    pieces, accepted = list[_Piece](), 0
    for table in sorted(page.find_tables(), key=lambda found: found.bbox[1]):
        inside = {word for word in words if _contains(table.bbox, word.box)}
        rows = table.extract()
        if not _is_faithful(rows, inside):
            continue  # se lee como texto corrido
        text = series.start(max(len(row) for row in rows), is_first=accepted == 0)
        accepted += 1
        words = [word for word in words if word not in inside]
        pieces += _table_pieces(table, rows, text)
    series.end_page(has_tables=accepted > 0)
    pieces += _paragraphs(_lines(words))
    return sorted(pieces, key=lambda piece: (piece.box[1], piece.box[0]))


def _is_faithful(rows: list[list[str | None]], words: set[_Word]) -> bool:
    """La tabla tiene varias filas y columnas, y sus celdas contienen todas las letras."""
    filled = [[cell for cell in row if cell and cell.strip()] for row in rows]
    if sum(len(row) > 1 for row in filled) < 2:
        return False
    in_cells = Counter("".join("".join(row) for row in filled))
    in_words = Counter("".join(word.text for word in words))
    for letters in (in_cells, in_words):
        for blank in [letter for letter in letters if letter.isspace()]:
            del letters[blank]
    return in_cells == in_words


def _table_pieces(table: Table, rows: list[list[str | None]], text: TableText) -> list[_Piece]:
    return [
        _Piece(_round(shape.bbox), line, is_row=True)
        for shape, cells in zip(table.rows, rows, strict=True)
        if (line := text.row({n: cell or "" for n, cell in enumerate(cells, start=1)}))
    ]


# Texto corrido ----------------------------------------------------------------------------------


def _lines(words: list[_Word]) -> list[_Piece]:
    """Agrupa palabras a la misma altura. Los huecos grandes se muestran como columnas."""
    rows: list[list[_Word]] = []
    for word in sorted(words, key=lambda w: (w.box[1], w.box[0])):
        middle = (word.box[1] + word.box[3]) / 2
        if rows and rows[-1][0].box[1] <= middle <= rows[-1][0].box[3]:
            rows[-1].append(word)
        else:
            rows.append([word])
    pieces = []
    for row in rows:
        row.sort(key=lambda w: w.box[0])
        text, has_columns = row[0].text, False
        for previous, word in pairwise(row):
            is_column = word.box[0] - previous.box[2] > _COLUMN_GAP * word.height
            has_columns |= is_column
            text += (" | " if is_column else " ") + word.text
        pieces.append(_Piece(_cover([word.box for word in row]), clean(text), is_row=has_columns))
    return pieces


def _paragraphs(lines: list[_Piece]) -> list[_Piece]:
    """Une líneas seguidas. Una línea con columnas es una fila y queda sola."""
    merged: list[_Piece] = []
    for line in lines:
        previous = merged[-1] if merged else None
        height = line.box[3] - line.box[1]
        if (
            previous is not None
            and not previous.is_row
            and not line.is_row
            and line.box[1] - previous.box[3] < _LINE_GAP * height
        ):
            box = _cover([previous.box, line.box])
            merged[-1] = _Piece(box, f"{previous.text}\n{line.text}")
        else:
            merged.append(line)
    return merged


def _contains(outer: Sequence[float], box: _Box) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _cover(boxes: list[_Box]) -> _Box:
    return _round(
        (
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
        )
    )


def _round(box: Sequence[float]) -> _Box:
    x0, top, x1, bottom = (round(float(value), 1) for value in box)
    return x0, top, x1, bottom
