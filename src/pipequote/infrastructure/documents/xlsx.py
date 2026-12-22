"""Libros de Excel: un bloque por fila, con el número de fila que ve la persona."""

import re
import zipfile
from datetime import date, datetime, time
from decimal import Decimal
from fractions import Fraction
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.worksheet.worksheet import Worksheet

from pipequote.contracts.enums import ExceptionCode, ParseStatus
from pipequote.domain.extraction_check import merged_mark
from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawBlock,
    RawWarning,
    UnreadableFileError,
    at_row,
    squash,
)
from pipequote.infrastructure.documents.limits import (
    LOGO_MAX_BYTES,
    MAX_FORMULA_ROWS,
    MAX_ROWS,
)
from pipequote.infrastructure.documents.tables import TableText, column_letter

type _Grid = dict[int, dict[int, str]]


def read_xlsx(content: bytes) -> ParsedFile:
    # Excel guarda la fórmula y su último resultado. Hay que abrir el libro dos veces para saber
    # si falta el resultado: aquí no se calcula ninguna fórmula.
    values = load_workbook(BytesIO(content), data_only=True).worksheets
    sources = load_workbook(BytesIO(content)).worksheets
    blocks, warnings, notices = list[RawBlock](), list[RawWarning](), list[str]()
    for index, (sheet, source) in enumerate(zip(values, sources, strict=True), start=1):
        grid, unresolved = _read_grid(sheet, source)
        _mark_merged(sheet, grid)
        table = TableText()
        for row_no in sorted(grid):
            if text := table.row(grid[row_no]):
                where = at_row(row_no, sheet.title)
                blocks.append(RawBlock(f"S{index}-R{row_no:02d}", where, text))
        if len(blocks) > MAX_ROWS:
            raise UnreadableFileError(f"supera el límite de {MAX_ROWS} filas")
        for row_no, cells in sorted(unresolved.items()):
            detail = f"fórmula sin resultado en {', '.join(cells)} de la hoja «{sheet.title}»"
            where = at_row(row_no, sheet.title)
            warnings.append(RawWarning(ExceptionCode.FORMULA_WITHOUT_VALUE, detail, where))
        notices += _hidden_parts(sheet, grid)
    if len(warnings) > MAX_FORMULA_ROWS:
        raise UnreadableFileError(
            f"{len(warnings)} filas tienen fórmulas sin resultado; ábrelo en Excel, guárdalo y "
            "vuelve a cargarlo"
        )
    warnings += _unread_drawings(content)
    if notices:
        warnings.append(RawWarning(ExceptionCode.DOCUMENT_NOTICE, "; ".join(notices)))
    is_partial = any(w.code is not ExceptionCode.DOCUMENT_NOTICE for w in warnings)
    status = ParseStatus.PARTIAL if is_partial else ParseStatus.OK
    return ParsedFile(status, len(values), blocks, warnings)


def _read_grid(sheet: Worksheet, source: Worksheet) -> tuple[_Grid, dict[int, list[str]]]:
    """Texto por fila y columna, y celdas cuya fórmula no tiene un resultado utilizable."""
    grid: _Grid = {}
    unresolved: dict[int, list[str]] = {}
    # `_cells` contiene solo las celdas guardadas. Recorrer la hoja con `iter_rows` crearía
    # millones de celdas si alguien dio formato a la última fila.
    for (row_no, column), cell in sheet._cells.items():
        if not isinstance(cell, Cell):
            continue  # celda cubierta por otra unida
        text = _cell_text(cell)
        has_formula = source._cells[row_no, column].data_type == "f"
        if cell.data_type == "e" or (has_formula and not text):
            unresolved.setdefault(row_no, []).append(f"{column_letter(column)}{row_no}")
            text = f"[fórmula sin resultado] {text}"
        if cell.comment is not None:
            text = f"{text} [comentario: {squash(cell.comment.text)}]"
        if text.strip():
            grid.setdefault(row_no, {})[column] = text
    return grid, unresolved


def _cell_text(cell: Cell) -> str:
    """El valor guardado, sin los adornos del formato.

    Excel puede mostrar `1.20` como «1.200» según el formato; aquí se da siempre el valor real.
    """
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "VERDADERO" if value else "FALSO"
    if isinstance(value, datetime) and value.time() == time():
        return value.date().isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, int | float | Decimal):
        return _number_text(value, cell.number_format)
    return str(value)


def _number_text(value: float | Decimal, number_format: str) -> str:
    # 15 cifras significativas son las que conserva Excel: 0.1 + 0.2 se lee 0.3.
    number = Decimal(format(value, ".15g"))
    if "%" in number_format:
        return f"{_plain(number * 100)} %"
    if re.search(r"[?#0]/[?#0-9]", number_format):
        fraction = Fraction(number).limit_denominator(64)
        if abs(fraction - Fraction(number)) < Fraction(1, 10_000):
            whole, rest = divmod(fraction, 1)
            return " ".join(str(part) for part in (whole, rest) if part) or "0"
    return _plain(number)


def _plain(number: Decimal) -> str:
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _mark_merged(sheet: Worksheet, grid: _Grid) -> None:
    """Señala las filas que comparten una celda unida en vertical.

    No se repite el valor: si fuera una cantidad, parecería pedida una vez por cada fila.
    """
    for merged in sheet.merged_cells.ranges:
        first, column = merged.min_row, merged.min_col
        if not grid.get(first, {}).get(column):
            continue
        for row_no in grid:
            if first < row_no <= merged.max_row:
                grid[row_no].setdefault(column, merged_mark(f"{column_letter(column)}{first}"))


def _hidden_parts(sheet: Worksheet, grid: _Grid) -> list[str]:
    """Lo oculto se lee igual, pero quien revisa debe saber que el cliente quizá no lo ve."""
    if not grid:
        return []
    name = f"«{sheet.title}»"
    if sheet.sheet_state != "visible":
        return [f"la hoja {name} está oculta"]
    found = []
    rows = [str(n) for n in sorted(grid) if n in sheet.row_dimensions and _is_hidden_row(sheet, n)]
    if rows:
        found.append(f"filas ocultas en {name}: {', '.join(rows)}")
    used = {column for cells in grid.values() for column in cells}
    columns = [
        column_letter(column)
        for column in sorted(used)
        if any(
            dimension.hidden and (dimension.min or 0) <= column <= (dimension.max or 0)
            for dimension in sheet.column_dimensions.values()
        )
    ]
    if columns:
        found.append(f"columnas ocultas en {name}: {', '.join(columns)}")
    return found


def _is_hidden_row(sheet: Worksheet, row_no: int) -> bool:
    return bool(sheet.row_dimensions[row_no].hidden)


def _unread_drawings(content: bytes) -> list[RawWarning]:
    """Imágenes y cuadros de texto. La biblioteca los ignora sin avisar."""
    with zipfile.ZipFile(BytesIO(content)) as book:
        images = [e.file_size for e in book.infolist() if e.filename.startswith("xl/media/")]
        has_text_box = any(
            b"<a:t>" in book.read(entry)
            for entry in book.infolist()
            if re.fullmatch(r"xl/drawings/drawing\d+\.xml", entry.filename)
        )
    if has_text_box or any(size >= LOGO_MAX_BYTES for size in images):
        detail = "el libro tiene imágenes o cuadros de texto cuyo contenido no se lee"
        return [RawWarning(ExceptionCode.PAGE_WITHOUT_TEXT, detail)]
    if images:
        detail = "el libro tiene imágenes pequeñas que no se leen"
        return [RawWarning(ExceptionCode.DOCUMENT_NOTICE, detail)]
    return []
