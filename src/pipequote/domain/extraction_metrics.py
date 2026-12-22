"""Compara una extracción con la respuesta anotada (docs/11, §2)."""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    Criticality,
    RequirementKind,
    ScopeType,
)
from pipequote.contracts.extraction import ExtractedItem, RequirementScope
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import read_user_value
from pipequote.domain.normalization.values import clean, counted_uom, parse_quantity_e3

QUANTITY, UOM, CATEGORY = "quantity", "uom", "category"


@dataclass(frozen=True)
class ExpectedItem:
    """Valores tal como los escribió el cliente. Un atributo tiene dos si se contradicen."""

    category: Category | None
    quantity: str | None
    uom: str | None
    attributes: Mapping[AttributeCode, tuple[str, ...]]


@dataclass(frozen=True)
class ExpectedRequirement:
    """`items`: posiciones, desde 0, de las partidas a las que se aplica."""

    kind: RequirementKind
    items: frozenset[int]


@dataclass(frozen=True)
class Expected:
    items: tuple[ExpectedItem, ...]
    requirements: tuple[ExpectedRequirement, ...]


@dataclass
class Tally:
    """Aciertos, valores de más y valores que faltaron."""

    correct: int = 0
    extra: int = 0
    missed: int = 0

    def add(self, other: "Tally") -> None:
        self.correct += other.correct
        self.extra += other.extra
        self.missed += other.missed

    @property
    def extracted(self) -> int:
        return self.correct + self.extra

    @property
    def annotated(self) -> int:
        return self.correct + self.missed


type FieldKey = tuple[Category | None, str]


@dataclass
class Score:
    """`fields` va por familia y campo: un promedio puede ocultar un fallo sistemático."""

    items: Tally = field(default_factory=Tally)
    requirements: Tally = field(default_factory=Tally)
    fields: dict[FieldKey, Tally] = field(default_factory=lambda: defaultdict(Tally))

    def add(self, other: "Score") -> None:
        self.items.add(other.items)
        self.requirements.add(other.requirements)
        for key, tally in other.fields.items():
            self.fields[key].add(tally)

    def total(self, keys: Iterable[FieldKey] | None = None) -> Tally:
        total = Tally()
        for key in self.fields if keys is None else keys:
            total.add(self.fields.get(key, Tally()))
        return total

    def critical(self, knowledge: Knowledge) -> Tally:
        return self.total(key for key in self.fields if is_critical(*key, knowledge))


def is_critical(category: Category | None, name: str, knowledge: Knowledge) -> bool:
    if name in (QUANTITY, UOM, CATEGORY):
        return True
    rules = knowledge.rules[category] if category else ()
    return any(r.code == name and r.criticality is Criticality.CRITICAL for r in rules)


def interval(hits: int, total: int) -> tuple[float, float] | None:
    """Intervalo de Wilson del 95 %.

    Supone datos independientes. Los de un mismo correo no lo son: la incertidumbre real es mayor.
    """
    if total == 0:
        return None
    z = 1.959964
    rate = hits / total
    center = rate + z * z / (2 * total)
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return max(0.0, (center - margin) / scale), min(1.0, (center + margin) / scale)


def score_extraction(payload: ExtractionPayload, expected: Expected, knowledge: Knowledge) -> Score:
    score = Score()
    found, wanted = _read_items(payload, expected)
    pairs = _pair_up(found, wanted, knowledge)
    found_for = {w: f for f, w in pairs.items()}

    for position, values in enumerate(wanted):
        have = found[found_for[position]] if position in found_for else []
        if expected.items[position].category is None:
            # Fuera de las seis familias los atributos no se usan: no se anotan ni se cuentan.
            have = [(name, raw) for name, raw in have if name in (CATEGORY, QUANTITY, UOM)]
        _count(score, expected.items[position].category, have, values, knowledge)
    for position, values in enumerate(found):
        if position not in pairs:
            _count(score, payload.items[position].category, values, [], knowledge)
    score.items = Tally(len(pairs), len(found) - len(pairs), len(wanted) - len(pairs))

    reach = Counter(
        (r.kind, frozenset(pairs[i] for i in _targets(r.scope, payload.items) if i in pairs))
        for r in payload.requirements
    )
    annotated = Counter((r.kind, r.items) for r in expected.requirements)
    correct = (reach & annotated).total()
    score.requirements = Tally(correct, reach.total() - correct, annotated.total() - correct)
    return score


def pair_items(
    payload: ExtractionPayload, expected: Expected, knowledge: Knowledge
) -> dict[int, int]:
    """Partida extraída → partida anotada a la que corresponde."""
    return _pair_up(*_read_items(payload, expected), knowledge)


type _Values = list[tuple[str, str]]


def _read_items(
    payload: ExtractionPayload, expected: Expected
) -> tuple[list[_Values], list[_Values]]:
    return (
        [_values(item) for item in payload.items],
        [_expected_values(item) for item in expected.items],
    )


def _values(item: ExtractedItem) -> _Values:
    values = [(str(attribute.code), attribute.value_raw) for attribute in item.attributes]
    quantity = item.quantity_raw.value if item.quantity_raw else None
    uom = item.uom_raw.value if item.uom_raw else None
    return values + _common_values(item.category, quantity, uom)


def _expected_values(item: ExpectedItem) -> _Values:
    values = [(str(code), raw) for code, raws in item.attributes.items() for raw in raws]
    return values + _common_values(item.category, item.quantity, item.uom)


def _common_values(category: str | None, quantity: str | None, uom: str | None) -> _Values:
    named = ((CATEGORY, category), (QUANTITY, quantity), (UOM, uom))
    return [(name, value) for name, value in named if value]


def _reading(name: str, raw: str, knowledge: Knowledge) -> object:
    """Dos escrituras del mismo valor son iguales; una desconocida, solo si es idéntica."""
    if name == QUANTITY:
        return parse_quantity_e3(raw) or clean(raw)
    if name == UOM:
        return counted_uom(raw) or clean(raw)
    if name == CATEGORY:
        return raw
    return read_user_value(AttributeCode(name), raw, knowledge) or clean(raw)


def _compare(found: _Values, wanted: _Values, knowledge: Knowledge) -> dict[str, Tally]:
    have = Counter((name, _reading(name, raw, knowledge)) for name, raw in found)
    want = Counter((name, _reading(name, raw, knowledge)) for name, raw in wanted)
    tallies: dict[str, Tally] = defaultdict(Tally)
    for (name, _), count in (have & want).items():
        tallies[name].correct += count
    for (name, _), count in (have - want).items():
        tallies[name].extra += count
    for (name, _), count in (want - have).items():
        tallies[name].missed += count
    return tallies


def _count(
    score: Score, category: Category | None, found: _Values, wanted: _Values, knowledge: Knowledge
) -> None:
    for name, tally in _compare(found, wanted, knowledge).items():
        score.fields[category, name].add(tally)


def _pair_up(
    found: Sequence[_Values], wanted: Sequence[_Values], knowledge: Knowledge
) -> dict[int, int]:
    """Empareja cada partida extraída con la anotada que más se le parece."""
    options = []
    for f, have in enumerate(found):
        for w, want in enumerate(wanted):
            tallies = _compare(have, want, knowledge)
            # Compartir solo la unidad o la familia no basta para decir que es la misma partida.
            if any(t.correct for name, t in tallies.items() if name not in (UOM, CATEGORY)):
                options.append((-sum(t.correct for t in tallies.values()), abs(f - w), f, w))
    pairs: dict[int, int] = {}
    for _, _, f, w in sorted(options):
        if f not in pairs and w not in pairs.values():
            pairs[f] = w
    return pairs


def _targets(scope: RequirementScope, items: Sequence[ExtractedItem]) -> list[int]:
    return [
        position
        for position, item in enumerate(items)
        if scope.type is ScopeType.ALL
        or (scope.type is ScopeType.CATEGORY and item.category in scope.categories)
        or (scope.type is ScopeType.ITEMS and item.item_ref in scope.item_refs)
    ]
