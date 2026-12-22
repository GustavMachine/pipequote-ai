"""Lectura sin IA: alias y expresiones regulares, para trabajar sin red, clave ni costo.

Usa el mismo extractor que sirve de punto de comparación (`baseline`) y le añade lo que necesita
una persona: conserva la escritura del cliente y señala los renglones que parecen pedir algo y
nadie recogió. No entiende frases: lo que no está en una tabla o una lista, se avisa.
"""

import re
from collections.abc import Iterator, Mapping

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.extraction import (
    CitedValue,
    Evidence,
    ExtractedItem,
    ExtractedRequirement,
)
from pipequote.domain.baseline import extract_with_rules, find_category
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization.values import clean, parse_uom

_NUMBER_AND_WORD = re.compile(r"(?<![\w.,/])\d+(?:[.,]\d+)? ?([^\W\d]+[.²2]?)")


def read_with_rules(blocks: Mapping[str, str], knowledge: Knowledge) -> ExtractionPayload:
    read = extract_with_rules(blocks, knowledge)
    items = [_as_written(item, blocks) for item in read.items]
    taken = {item.description_raw for item in read.items}
    requirements = [
        requirement.model_copy(
            update={
                "value_raw": _original(blocks, requirement.evidence),
                "evidence": _evidence(blocks, requirement.evidence),
            }
        )
        for requirement in read.requirements
    ]
    return ExtractionPayload(
        items=items,
        requirements=requirements,
        unparsed_fragments=list(_left_out(blocks, taken, requirements)),
    )


# Escritura original -----------------------------------------------------------------------------


def _find(text: str, value: str) -> str | None:
    """El trozo de `text` que corresponde a `value`, ya pasado por `clean`."""
    for start in range(len(text)):
        if not clean(text[start]) or not value.startswith(clean(text[start])[:1]):
            continue
        # Las comillas dobles escritas con dos apóstrofos acortan el texto; nunca se alarga mucho.
        for end in range(start + 1, min(len(text), start + 2 * len(value) + 8) + 1):
            if clean(text[start:end]) == value:
                return text[start:end]
    return None


def _original(blocks: Mapping[str, str], source: Evidence) -> str:
    text = blocks[source.block_id]
    # En una tabla, «und» está también en el título de la columna: primero se mira el contenido.
    places = [*_cells(text), text] if " | " in text else [text]
    return next((found for place in places if (found := _find(place, source.quote))), source.quote)


def _cells(text: str) -> list[str]:
    """Contenido de cada celda de una fila escrita como «Título: valor | Título: valor»."""
    return [cell.partition(": ")[2].strip() for cell in text.split(" | ") if ": " in cell]


def _evidence(blocks: Mapping[str, str], source: Evidence) -> Evidence:
    return Evidence(block_id=source.block_id, quote=_original(blocks, source))


def _as_written(item: ExtractedItem, blocks: Mapping[str, str]) -> ExtractedItem:
    def cited(value: CitedValue | None) -> CitedValue | None:
        if value is None:
            return None
        source = _evidence(blocks, value.evidence)
        return CitedValue(value=source.quote, evidence=source)

    attributes = [
        attribute.model_copy(
            update={
                "value_raw": _original(blocks, attribute.evidence),
                "evidence": _evidence(blocks, attribute.evidence),
            }
        )
        for attribute in item.attributes
    ]
    return item.model_copy(
        update={
            "description_raw": _description(item, blocks),
            "quantity_raw": cited(item.quantity_raw),
            "uom_raw": cited(item.uom_raw),
            "attributes": attributes,
        }
    )


def _description(item: ExtractedItem, blocks: Mapping[str, str]) -> str:
    """El renglón del cliente o, en una tabla, la celda que nombra el producto.

    Es lo que se verá en la cotización: la fila entera incluiría la cantidad y el número de orden.
    """
    sources = [value.evidence for value in (item.quantity_raw, item.uom_raw) if value]
    sources += [attribute.evidence for attribute in item.attributes]
    if not sources:
        return item.description_raw
    text = blocks[sources[0].block_id]
    if " | " in text and (cells := _cells(text)):
        named = [cell for cell in cells if find_category(clean(cell))]
        return max(named or cells, key=len)
    line = next((ln for ln in text.splitlines() if clean(ln) == item.description_raw), None)
    return " ".join(line.split()).lstrip("-–•*· ") if line else item.description_raw


# Lo que nadie recogió ---------------------------------------------------------------------------


def _left_out(
    blocks: Mapping[str, str], taken: set[str], requirements: list[ExtractedRequirement]
) -> Iterator[Evidence]:
    """Renglones con un producto y un número, o con una cantidad y su unidad.

    Es preferible avisar de más: un pedido omitido en silencio no se descubre hasta el reclamo. Las
    filas de las tablas no se miran aquí, porque la comprobación general ya exige recogerlas.
    """
    for block_id, text in blocks.items():
        if " | " in text:
            continue
        for line in text.splitlines():
            rest = clean(line)
            for requirement in requirements:
                if requirement.evidence.block_id == block_id:
                    rest = rest.replace(clean(requirement.evidence.quote), " ")
            asks = len(_amounts(rest))
            is_taken = clean(line) in taken
            if is_taken and asks < 2:
                continue
            if asks or (not is_taken and find_category(rest) and re.search(r"\d", rest)):
                yield Evidence(block_id=block_id, quote=" ".join(line.split()))


def _amounts(text: str) -> list[str]:
    """Cantidades seguidas de una unidad de venta o de una familia de productos."""
    words = [match[1] for match in _NUMBER_AND_WORD.finditer(text)]
    return [word for word in words if parse_uom(word) or find_category(word)]
