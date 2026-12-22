"""Archivos de texto y CSV."""

import codecs
import csv
import io
from collections import Counter

from pipequote.contracts.enums import ParseStatus
from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawBlock,
    UnreadableFileError,
    at_row,
    clean,
    paragraphs,
)
from pipequote.infrastructure.documents.limits import MAX_ROWS
from pipequote.infrastructure.documents.tables import TableText


def decode(content: bytes) -> str:
    """UTF-8, UTF-16 con marca, o la codificación de Windows para español."""
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise UnreadableFileError("el contenido no es texto")


def read_txt(content: bytes) -> ParsedFile:
    blocks = [
        RawBlock(f"R{line:02d}", at_row(line), text) for line, text in paragraphs(decode(content))
    ]
    _check_rows(len(blocks))
    return ParsedFile(ParseStatus.OK, None, blocks)


def read_csv(content: bytes) -> ParsedFile:
    text = clean(decode(content))
    table, blocks, line = TableText(), list[RawBlock](), 0
    reader = csv.reader(io.StringIO(text), delimiter=_delimiter(text))
    while True:
        line = reader.line_num + 1  # una fila con saltos de línea empieza antes de donde acaba
        try:
            cells = next(reader)
        except StopIteration:
            break
        except csv.Error as error:
            raise UnreadableFileError("el CSV está mal formado") from error
        if row := table.row(dict(enumerate(cells, start=1))):
            blocks.append(RawBlock(f"R{line:02d}", at_row(line), row))
    _check_rows(len(blocks))
    return ParsedFile(ParseStatus.OK, None, blocks)


def _delimiter(text: str) -> str:
    """El separador que produce más filas con el mismo número de columnas."""

    def score(delimiter: str) -> tuple[int, int]:
        sample = io.StringIO("\n".join(text.split("\n")[:50]))
        try:
            widths = Counter(len(row) for row in csv.reader(sample, delimiter=delimiter) if row)
        except csv.Error:
            return (0, 0)
        del widths[1]
        if not widths:
            return (0, 0)
        width, rows = widths.most_common(1)[0]
        return (rows, width)

    return max(";\t,|", key=score)


def _check_rows(count: int) -> None:
    if count > MAX_ROWS:
        raise UnreadableFileError(f"supera el límite de {MAX_ROWS} filas")
