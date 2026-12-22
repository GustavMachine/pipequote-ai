"""Comprueba sin IA lo que devolvió el modelo (M03, docs/06 §2).

Nada se acepta por venir del modelo: cada dato debe estar, entero, en el bloque que cita. Lo que no
lo está se descarta, y lo que el modelo dejó sin recoger se señala. Este módulo no sabe si un dato
significa lo que el modelo dice; eso solo se mide con casos anotados.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import AttributeCode, ExceptionCode, ScopeType
from pipequote.contracts.extraction import (
    CitedValue,
    Evidence,
    ExtractedAttribute,
    ExtractedItem,
    ExtractedRequirement,
)
from pipequote.domain.normalization.values import clean, parse_uom

_QUANTITY_LABEL = re.compile(r"(?:cant|cantidad|qty|quantity|ctd)\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_MERGED = re.compile(r"\[unida con [A-Z]+(\d+)\]")
# En estos atributos una letra de más o de menos nombra otro producto: 316 y 316L, 10 y 10S.
_WHOLE_WORD = frozenset({AttributeCode.MATERIAL, AttributeCode.SCHEDULE})


@dataclass(frozen=True)
class Issue:
    """Algo que debe ver una persona. `item_ref` nulo: no pertenece a ninguna partida."""

    code: ExceptionCode
    item_ref: str | None
    detail: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CheckedExtraction:
    """`payload` contiene solo lo comprobado."""

    payload: ExtractionPayload
    issues: tuple[Issue, ...]

    @property
    def is_clean(self) -> bool:
        return not self.issues


def check_extraction(payload: ExtractionPayload, blocks: Mapping[str, str]) -> CheckedExtraction:
    """`blocks` va del identificador al texto, en el orden del documento."""
    return _Checker(blocks).run(payload)


# Filas de tabla ---------------------------------------------------------------------------------


def merged_mark(cell: str) -> str:
    """Lo que se lee en las filas cubiertas por una celda unida que empieza en `cell`."""
    return f"[unida con {cell}]"


def _merged_cells(block_id: str, text: str) -> Iterator[tuple[str, str]]:
    """Celdas unidas a las que remite una fila: columna y bloque donde está escrito el dato."""
    table = block_id.rpartition("-")[0]
    for cell in text.split(" | "):
        label, _, content = cell.partition(": ")
        if mark := _MERGED.fullmatch(content.strip()):
            yield label, f"{table}-R{int(mark[1]):02d}"


def _shares_cell(home: str, source: str, value: str, blocks: Mapping[str, str]) -> bool:
    """Si `home` remite a una celda de `source` que contiene el valor: es un solo dato."""
    cells = [cell.partition(": ") for cell in blocks[source].split(" | ")]
    return any(
        place == source and name == label and is_quoted(value, text, text)
        for label, place in _merged_cells(home, blocks[home])
        for name, _, text in cells
    )


def quantity_cell(text: str) -> str | None:
    """Celda de cantidad de una fila de tabla, o `None` si la fila no tiene.

    Sin encabezado reconocido, una fila pide algo cuando trae un número y una unidad en celdas
    separadas; si hay varios números no se sabe cuál es la cantidad y se devuelven juntos.
    """
    cells = [cell.partition(": ") for cell in text.split(" | ")]
    labelled = [(label, value) for label, separator, value in cells if separator and value.strip()]
    for label, value in labelled:
        if _QUANTITY_LABEL.match(clean(label)):
            return value
    numbers = [value for _, value in labelled if _NUMBER.fullmatch(value.strip())]
    has_uom = any(parse_uom(value) for _, value in labelled)
    return " | ".join(numbers) if numbers and has_uom else None


def _table_rows(blocks: Mapping[str, str], cells: Mapping[str, str]) -> Iterator[str]:
    """Filas que alguien debe recoger: las que traen cantidad y sus vecinas con varios datos.

    Así una partida sin cantidad tampoco se pierde. Los títulos ocupan una sola celda.
    """
    tables = {block_id.rpartition("-")[0] for block_id in cells}
    for block_id, text in blocks.items():
        has_data = sum(": " in cell for cell in text.split(" | ")) > 1
        if block_id in cells or (has_data and block_id.rpartition("-")[0] in tables):
            yield block_id


# Búsqueda literal -------------------------------------------------------------------------------


def _positions(text: str, part: str) -> Iterator[int]:
    start = text.find(part)
    while start >= 0:
        yield start
        start = text.find(part, start + 1)


def _is_cut(text: str, start: int, end: int, whole_word: bool) -> bool:
    """Si el fragmento parte un número o una fracción: `6` en `60`, `1/2` en `1 1/2`."""
    before, value, after = text[:start], text[start:end], text[end:]
    if value[0].isdigit() and re.search(r"\d[.,/-]?$", before):
        return True
    if value[-1].isdigit() and re.match(r"[.,/-]?\d", after):
        return True
    # Solo 1, 2 y 3 llevan fracción en los diámetros: `SCH 40 1/2"` son dos datos distintos.
    if re.match(r"\d+/\d", value) and re.search(r"(?:^|[^\w.,])[1-3][ -]$", before):
        return True
    if re.search(r"(?:^|[^\w.,])[1-3]$", value) and re.match(r"[ -]\d+/\d", after):
        return True
    return whole_word and bool(
        (value[0].isalnum() and before[-1:].isalnum())
        or (value[-1].isalnum() and after[:1].isalnum())
    )


def is_quoted(value: str, quote: str, text: str, *, whole_word: bool = False) -> bool:
    """El valor está en la cita, la cita en el bloque, y el valor no es un trozo de otro."""
    value, quote, text = clean(value), clean(quote), clean(text)
    if not value or not quote:
        return False
    return any(
        not _is_cut(text, at + offset, at + offset + len(value), whole_word)
        for at in _positions(text, quote)
        for offset in _positions(quote, value)
    )


# Comprobación -----------------------------------------------------------------------------------


class _Checker:
    def __init__(self, blocks: Mapping[str, str]) -> None:
        self._blocks = blocks
        self._cells = {
            block_id: cell
            for block_id, text in blocks.items()
            if (cell := quantity_cell(text)) is not None
        }
        self._issues: list[Issue] = []
        self._taken: set[str] = set()
        """Filas cuya cantidad ya usó una partida."""

    def run(self, payload: ExtractionPayload) -> CheckedExtraction:
        covered = _covered_rows(payload, self._blocks)
        items = [checked for item in payload.items if (checked := self._item(item)) is not None]
        requirements = self._requirements(payload.requirements, {item.item_ref for item in items})
        for block_id in _table_rows(self._blocks, self._cells):
            if block_id not in covered:
                reason = "ninguna partida recoge esta fila"
                self._report(ExceptionCode.UNREFERENCED_ROW, None, block_id, reason)
        unparsed = []
        for fragment in payload.unparsed_fragments:
            text = self._blocks.get(fragment.block_id)
            if text is not None and is_quoted(fragment.quote, fragment.quote, text):
                unparsed.append(fragment)
                self._report(
                    ExceptionCode.UNREFERENCED_ROW,
                    None,
                    fragment.block_id,
                    "no se entendió",
                    value=fragment.quote,
                )
        return CheckedExtraction(
            ExtractionPayload(items=items, requirements=requirements, unparsed_fragments=unparsed),
            tuple(self._issues),
        )

    def _report(
        self,
        code: ExceptionCode,
        item_ref: str | None,
        block_id: str,
        reason: str,
        **detail: str,
    ) -> None:
        text = self._blocks.get(block_id)
        place = {"block_id": block_id, "text": text} if text is not None else {}
        self._issues.append(Issue(code, item_ref, {**place, "reason": reason, **detail}))

    def _reject(
        self, item_ref: str | None, name: str, value: str, source: Evidence, why: str
    ) -> None:
        self._report(
            ExceptionCode.EVIDENCE_NOT_FOUND,
            item_ref,
            source.block_id,
            why,
            field=name,
            value=value,
            quote=source.quote,
        )

    def _problem(self, value: str, source: Evidence, *, whole_word: bool = False) -> str | None:
        text = self._blocks.get(source.block_id)
        if text is None:
            return "el bloque citado no existe"
        if not is_quoted(source.quote, source.quote, text):
            return "la cita no está en el documento"
        if not is_quoted(value, source.quote, text, whole_word=whole_word):
            return "el valor no está completo en la cita"
        return None

    def _item(self, item: ExtractedItem) -> ExtractedItem | None:
        issues_before = len(self._issues)
        quantity = self._quantity(item)
        uom = self._cited(item, "uom", item.uom_raw)
        home = item.quantity_raw.evidence.block_id if item.quantity_raw else None
        attributes = [a for a in item.attributes if self._attribute_is_valid(item, a, home)]
        sources = [value.evidence for value in (quantity, uom) if value]
        sources += [attribute.evidence for attribute in attributes]
        if not sources:
            # Nada la respalda: no es una partida. Sus avisos quedan en la solicitud.
            own = self._issues[issues_before:]
            self._issues[issues_before:] = [Issue(i.code, None, i.detail) for i in own] or [
                Issue(
                    ExceptionCode.EVIDENCE_NOT_FOUND,
                    None,
                    {
                        "field": "item",
                        "value": item.description_raw,
                        "reason": "la partida no cita ningún dato",
                    },
                )
            ]
            return None
        return item.model_copy(
            update={
                "description_raw": self._description(item.description_raw, sources),
                "quantity_raw": quantity,
                "uom_raw": uom,
                "attributes": attributes,
            }
        )

    def _cited(self, item: ExtractedItem, name: str, cited: CitedValue | None) -> CitedValue | None:
        if cited is None:
            return None
        if problem := self._problem(cited.value, cited.evidence):
            self._reject(item.item_ref, name, cited.value, cited.evidence, problem)
            return None
        return cited

    def _quantity(self, item: ExtractedItem) -> CitedValue | None:
        """Una cantidad dudosa se descarta: la línea queda sin cantidad y bloquea."""
        cited = self._cited(item, "quantity", item.quantity_raw)
        if cited is None:
            return None
        block_id = cited.evidence.block_id
        problem = None
        if (cell := self._cells.get(block_id)) is not None:
            if not is_quoted(cited.value, cell, cell):
                problem = f"la columna de cantidad dice «{cell}»"
            elif block_id in self._taken:
                problem = "otra partida ya usa la cantidad de esa fila"
        elif any(attribute.evidence.block_id in self._cells for attribute in item.attributes):
            problem = "la cantidad no está en la fila del producto"
        if problem is None and not _NUMBER.fullmatch(cited.value.strip()):
            problem = "no es un número"
        if problem is not None:
            self._reject(item.item_ref, "quantity", cited.value, cited.evidence, problem)
            return None
        if cell is not None:
            self._taken.add(block_id)
        return cited

    def _attribute_is_valid(
        self, item: ExtractedItem, attribute: ExtractedAttribute, home: str | None
    ) -> bool:
        source = attribute.evidence
        problem = self._problem(
            attribute.value_raw, source, whole_word=attribute.code in _WHOLE_WORD
        )
        is_other_row = home in self._cells and source.block_id in self._cells
        if (
            problem is None
            and home is not None
            and is_other_row
            and source.block_id != home
            and not _shares_cell(home, source.block_id, attribute.value_raw, self._blocks)
        ):
            problem = "el dato está en la fila de otra partida"
        if problem is not None:
            self._reject(item.item_ref, attribute.code, attribute.value_raw, source, problem)
        return problem is None

    def _description(self, description: str, sources: Sequence[Evidence]) -> str:
        """La descripción se verá en la cotización: si no es literal, se usa el texto del bloque."""
        texts = [self._blocks[source.block_id] for source in sources]
        wanted = clean(description)
        if any(wanted in clean(text) for text in texts):
            return description
        return texts[0]

    def _requirements(
        self, requirements: Sequence[ExtractedRequirement], item_refs: set[str]
    ) -> list[ExtractedRequirement]:
        valid = []
        for requirement in requirements:
            source, scope = requirement.evidence, requirement.scope
            problem = self._problem(requirement.value_raw, source)
            refs = [ref for ref in scope.item_refs if ref in item_refs]
            if problem is None and scope.type is ScopeType.ITEMS and not refs:
                problem = "ninguna de sus partidas tiene respaldo"
            if problem is not None:
                self._reject(None, "requirement", requirement.value_raw, source, problem)
                continue
            scope = scope.model_copy(update={"item_refs": refs})
            valid.append(requirement.model_copy(update={"scope": scope}))
        return valid


def _covered_rows(payload: ExtractionPayload, blocks: Mapping[str, str]) -> set[str]:
    """Filas que alguien recogió.

    Una partida con cantidad solo cubre la fila de esa cantidad: si cita además otra fila, es que
    juntó dos pedidos en uno. Copiar una celda unida tampoco recoge la fila donde está escrita.
    """
    covered = {requirement.evidence.block_id for requirement in payload.requirements}
    for item in payload.items:
        if item.quantity_raw is not None:
            covered.add(item.quantity_raw.evidence.block_id)
        else:
            cited = {attribute.evidence.block_id for attribute in item.attributes}
            covered |= cited - {
                place
                for block_id in cited
                for _, place in _merged_cells(block_id, blocks.get(block_id, ""))
            }
    return covered
