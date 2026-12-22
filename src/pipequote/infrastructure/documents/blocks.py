"""Resultado común de los lectores, todavía sin identificadores de la base."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from pipequote.contracts.documents import BlockLocation
from pipequote.contracts.enums import ExceptionCode, ParseStatus

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class UnreadableFileError(Exception):
    """El archivo no se puede leer. El mensaje está redactado para la persona que lo revisa."""


@dataclass(frozen=True)
class RawBlock:
    ref: str
    """Posición dentro del documento, por ejemplo `S1-R04`."""
    location: BlockLocation
    text: str


@dataclass(frozen=True)
class RawWarning:
    code: ExceptionCode
    detail: str
    location: BlockLocation | None = None


@dataclass(frozen=True)
class ParsedFile:
    status: ParseStatus
    page_count: int | None
    blocks: list[RawBlock] = field(default_factory=list)
    warnings: list[RawWarning] = field(default_factory=list)


def at_page(page_no: int, bbox: tuple[float, float, float, float] | None = None) -> BlockLocation:
    return BlockLocation(page_no=page_no, sheet_name=None, row_no=None, bbox=bbox)


def at_row(row_no: int, sheet_name: str | None = None) -> BlockLocation:
    return BlockLocation(page_no=None, sheet_name=sheet_name, row_no=row_no, bbox=None)


def clean(text: str) -> str:
    """Quita los caracteres de control. No corrige ni reinterpreta nada más."""
    return _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def squash(text: str) -> str:
    """El texto en una sola línea, para el contenido de una celda."""
    return " ".join(clean(text).split())


def paragraphs(text: str) -> Iterator[tuple[int, str]]:
    """Párrafos separados por líneas en blanco, con el número de su primera línea."""
    start, lines = 0, list[str]()
    for number, line in enumerate([*clean(text).split("\n"), ""], start=1):
        if line.strip():
            start = start if lines else number
            lines.append(line.strip())
        elif lines:
            yield start, "\n".join(lines)
            lines = []
