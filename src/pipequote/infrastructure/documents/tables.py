"""Filas de tabla como texto, con el nombre de cada columna cuando se reconoce el encabezado."""

import re
import unicodedata
from collections.abc import Mapping

from pipequote.infrastructure.documents.blocks import squash

# Primera palabra de los encabezados habituales, sin tildes. Solo sirve para rotular columnas:
# si un encabezado no se reconoce, se usa la letra de la columna y no se pierde ningún dato.
_HEADER_WORDS = frozenset(
    """
    it item pos posicion n no nro num numero codigo cod code sku tag
    descripcion description detalle producto product articulo
    cant cantidad qty quantity ctd und un uni unid unidad unidades unit um uom medida
    material materiales grado grade diametro diam dia size tamano nps dn
    clase class rating presion sch schedule cedula espesor norma estandar standard
    marca brand extremos ends cara face tipo type trim
    observacion observaciones obs nota notas remarks comentario comentarios
    precio price importe total peso weight longitud length certificado entrega plazo
    """.split()  # noqa: SIM905 - como lista ocuparía cien líneas
)


def column_letter(index: int) -> str:
    """Nombre de columna al estilo de Excel, desde 1."""
    letters = ""
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _first_word(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return next(iter(re.findall(r"[a-z0-9]+", plain)), "")


def is_header(cells: Mapping[int, str]) -> bool:
    """Dos o más títulos conocidos, mayoría de la fila, y ningún número.

    La exigencia de que no haya cifras evita tomar por encabezado una fila de datos como
    «Material A105 | Clase 150», que pondría rótulos falsos a todas las siguientes.
    """
    known = sum(_first_word(text) in _HEADER_WORDS for text in cells.values())
    has_digits = any(re.search(r"\d", text) for text in cells.values())
    return known >= 2 and known * 2 > len(cells) and not has_digits


class TableText:
    """Convierte las filas de una tabla en texto, de arriba abajo."""

    def __init__(self) -> None:
        self._labels: dict[int, str] = {}

    def row(self, cells: Mapping[int, str]) -> str:
        """`cells` va por número de columna, desde 1. Devuelve «» si la fila está vacía."""
        filled = {column: text for column in sorted(cells) if (text := squash(cells[column]))}
        if is_header(filled):
            self._labels = filled
            return " | ".join(filled.values())
        if len(filled) == 1:
            [only] = filled.values()
            if not only.isdecimal():
                return only  # título o comentario que ocupa la fila
        return " | ".join(f"{self._label(column)}: {text}" for column, text in filled.items())

    def _label(self, column: int) -> str:
        return self._labels.get(column, column_letter(column)).rstrip(": ")
