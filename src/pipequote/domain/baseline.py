"""Extractor sin IA: alias y expresiones regulares (docs/06, §6).

Es el punto de comparación. Si el modelo no lo supera en un tipo de documento, ahí no hace falta.
"""

import re
from collections.abc import Iterator, Mapping

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    RequirementKind,
    RequirementNature,
    ScopeType,
)
from pipequote.contracts.extraction import (
    CitedValue,
    Evidence,
    ExtractedAttribute,
    ExtractedItem,
    ExtractedRequirement,
    RequirementScope,
)
from pipequote.domain.extraction_check import quantity_cell
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization.values import clean, counted_uom, parse_uom

_CATEGORIES = {
    Category.VALVE: r"v[áa]lvulas?|valves?",
    Category.FLANGE: r"bridas?|flanges?",
    Category.ELBOW: r"codos?|elbows?",
    Category.TEE: r"t[eé]{1,2}s?",
    Category.REDUCER: r"reducci[óo]n(?:es)?|reducers?",
    Category.PIPE: r"tubos?|tuber[íi]as?|pipes?",
}
_TYPES: Mapping[Category | None, frozenset[str]] = {
    Category.VALVE: frozenset({"GATE", "GLOBE", "BALL", "CHECK-SWING"}),
    Category.FLANGE: frozenset({"WN", "SO", "BL"}),
    Category.ELBOW: frozenset({"90-LR", "90-SR", "45-LR"}),
    Category.TEE: frozenset({"EQUAL", "REDUCING"}),
    Category.REDUCER: frozenset({"CONCENTRIC", "ECCENTRIC"}),
}
_INCHES = r"(?:\d?[¼½¾⅛⅜⅝⅞]|[1-3][ -]\d/\d|\d+/\d+|\d+)"
_UNIT = r'(?:"|pulgadas?\b|pulg\b\.?|in\b)'
_SIZE = re.compile(rf"\bnps {_INCHES}(?![\d./])|\bdn ?\d+|(?<![\w./]){_INCHES} ?{_UNIT}")
_SIZES = re.compile(
    rf"(?<![\w./])((?:nps )?{_INCHES}(?: ?{_UNIT})?)(?: ?x ?({_INCHES}(?: ?{_UNIT})?))"
    rf"(?: ?x ?({_INCHES}(?: ?{_UNIT})?))?(?![\w./])"
)
"""Diámetros unidos por una «x». Basta con que uno diga que son pulgadas: `4 x 2"`."""
_MARKER = re.compile(r"\W*\d{1,3}(?:[.)]| ?[-–])+ +(?=\D|\d+ )")
"""Número de orden de una lista: «3) », «3. », «3 - ». No es una cantidad."""
_LEADING = re.compile(r"\W*(\d+(?:[.,]\d+)?) (?:([^\W\d]+[.²]?) )?(?:de )?(.+)")
_TRAILING = re.compile(r"\W*(.+?)[ ,:;(=-]+(\d+(?:[.,]\d+)?) ?([^\W\d]+[.²2]?)\W*")
_SERVICES = {
    RequirementKind.TRANSPORT: r"transporte|flete",
    RequirementKind.COATING: r"pintura(?: \w+)?",
    RequirementKind.TEST: r"prueba hidrost[áa]tica|ensayos?",
}
_CERTIFICATE = re.compile(r"en ?10204[ -]3\.[12]|certificado 3\.[12]")


def extract_with_rules(blocks: Mapping[str, str], knowledge: Knowledge) -> ExtractionPayload:
    items: list[ExtractedItem] = []
    requirements: list[ExtractedRequirement] = []
    for block_id, text in blocks.items():
        found = list(_items(block_id, text, knowledge))
        items += [
            item.model_copy(update={"item_ref": f"I{number}"})
            for number, item in enumerate(found, start=len(items) + 1)
        ]
        if quantity_cell(text) is not None:
            continue
        rest = "\n".join(line for line in text.splitlines() if line_amount(line) is None)
        requirements += [
            requirement.model_copy(update={"requirement_ref": f"Q{number}"})
            for number, requirement in enumerate(
                _requirements(block_id, rest), start=len(requirements) + 1
            )
        ]
    return ExtractionPayload(items=items, requirements=requirements, unparsed_fragments=[])


def read_description(text: str, knowledge: Knowledge) -> ExtractedItem:
    """Familia y atributos que se reconocen en la descripción de un solo producto."""
    return _item("CATALOG", clean(text), None, None, knowledge)


def _items(block_id: str, text: str, knowledge: Knowledge) -> Iterator[ExtractedItem]:
    if quantity_cell(text) is not None:
        yield _item(block_id, clean(text), *_row_amount(text), knowledge)
        return
    for line in text.splitlines():
        if amount := line_amount(line):
            yield _item(block_id, clean(line), *amount, knowledge)


def line_amount(line: str) -> tuple[str, str | None] | None:
    """Cantidad y unidad de un renglón que pide un producto, o `None` si no se distinguen.

    Se lee «10 und de brida…», «10 bridas…» y «Brida…, 10 und». En «tubo x 6 m» o «tubo de 6 m» el
    número puede ser el largo de cada tubo, así que no se toma.
    """
    text = _MARKER.sub("", clean(line), count=1)
    if (match := _LEADING.fullmatch(text)) and find_category(f"{match[2] or ''} {match[3]}"):
        return match[1], match[2] if match[2] and counted_uom(match[2]) else None
    match = _TRAILING.fullmatch(text)
    if match and find_category(match[1]) and parse_uom(match[3]):
        if re.search(r"(?:^| )(?:x|de|largo|long\.?|longitud)$", match[1]):
            return None
        return match[2], match[3]
    return None


def _row_amount(text: str) -> tuple[str | None, str | None]:
    """En una fila sin encabezado, la cantidad suele ser el número más cercano a la unidad."""
    values = [clean(cell.partition(": ")[2]) for cell in text.split(" | ")]
    uom_at = next((i for i, value in enumerate(values) if parse_uom(value)), None)
    uom = values[uom_at] if uom_at is not None else None
    cell = clean(quantity_cell(text) or "")
    if " | " in cell and uom_at is not None:
        numbers = [i for i, value in enumerate(values) if re.fullmatch(r"\d+(?:[.,]\d+)*", value)]
        return values[min(numbers, key=lambda i: (abs(i - uom_at), i))], uom
    number = re.search(r"\d+(?:[.,]\d+)*", cell)
    return (number[0] if number else None), uom


def find_category(text: str) -> Category | None:
    """Familia que se nombra primero en un texto ya pasado por `clean`."""
    found = {
        match.start(): category
        for category, words in _CATEGORIES.items()
        if (match := re.search(rf"\b(?:{words})\b", text))
    }
    return found[min(found)] if found else None


def _item(
    block_id: str, text: str, quantity: str | None, uom: str | None, knowledge: Knowledge
) -> ExtractedItem:
    category = find_category(text)

    def cite(value: str | None) -> CitedValue | None:
        return CitedValue(value=value, evidence=_cite(block_id, value)) if value else None

    values = dict(_terms(text, category, knowledge))
    values |= _sizes(text, category)
    return ExtractedItem(
        item_ref="I",
        category=category,
        description_raw=text,
        quantity_raw=cite(quantity),
        uom_raw=cite(uom),
        attributes=[
            ExtractedAttribute(code=code, value_raw=value, evidence=_cite(block_id, value))
            for code in AttributeCode
            if (value := values.get(code))
        ],
    )


def _sizes(text: str, category: Category | None) -> dict[AttributeCode, str]:
    """Diámetro principal y, en tees y reducciones, el segundo. Ante la duda no devuelve nada."""
    sizes = [match[0] for match in _SIZE.finditer(text)]
    has_unit = re.compile(rf"nps |{_UNIT}")
    joined = next((m for m in _SIZES.finditer(text) if has_unit.search(m[0])), None)
    if category not in {Category.TEE, Category.REDUCER}:
        if joined and not has_unit.search(joined[1]):
            return {}  # `4 x 2"` en una pieza de un solo diámetro
        return {AttributeCode.NPS: sizes[0]} if sizes else {}
    if joined:
        sizes = [size for size in joined.groups() if size]
    if len(sizes) == 3:
        # Una tee se escribe corrida × corrida × derivación, o corrida × derivación × corrida.
        run, second, third = (re.sub(rf" ?{_UNIT}|nps ", "", size) for size in sizes)
        if run == second:
            sizes = [sizes[0], sizes[2]]
        elif run == third:
            sizes = sizes[:2]
    if len(sizes) > 2:
        return {}
    return dict(zip((AttributeCode.NPS, AttributeCode.NPS_2), sizes, strict=False))


def _terms(
    text: str, category: Category | None, knowledge: Knowledge
) -> Iterator[tuple[AttributeCode, str]]:
    """El alias más largo de cada atributo que aparezca como palabra completa."""
    seen = set()
    for (code, alias), value in sorted(knowledge.aliases.items(), key=lambda i: -len(i[0][1])):
        if code in seen or re.fullmatch(r"[\d.]+", alias):
            continue
        if code is AttributeCode.TYPE and value not in _TYPES.get(category, frozenset()):
            continue
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text):
            seen.add(code)
            yield code, alias


def _requirements(block_id: str, text: str) -> Iterator[ExtractedRequirement]:
    for sentence in re.split(r"(?<=\.) |\n", clean(text)):
        category = find_category(sentence)
        scope = RequirementScope(
            type=ScopeType.CATEGORY if category else ScopeType.ALL,
            categories=[category] if category else [],
            item_refs=[],
        )
        found = [
            (RequirementNature.SERVICE, kind, match[0])
            for kind, pattern in _SERVICES.items()
            if (match := re.search(pattern, sentence))
        ]
        if match := _CERTIFICATE.search(sentence):
            found.append((RequirementNature.CONSTRAINT, RequirementKind.CERTIFICATE, match[0]))
        for nature, kind, value in found:
            yield ExtractedRequirement(
                requirement_ref="Q",
                nature=nature,
                kind=kind,
                value_raw=value,
                scope=scope,
                evidence=_cite(block_id, value),
            )


def _cite(block_id: str, quote: str) -> Evidence:
    return Evidence(block_id=block_id, quote=quote)
