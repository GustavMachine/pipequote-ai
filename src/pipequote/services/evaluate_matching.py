"""Mide el motor de compatibilidad con pedidos construidos desde el catálogo (docs/11, §2).

Uso: python -m pipequote.services.evaluate_matching

De cada producto salen tres clases de pedido: el suyo, escrito como lo haría un cliente; el mismo
con un dato crítico cambiado; y el mismo con un dato crítico sin indicar. La respuesta correcta se
obtiene comparando textos en la tabla de productos, sin usar el motor ni la normalización.

Comprueba que las reglas se aplican bien. No comprueba que las reglas sean técnicamente correctas:
eso le corresponde a una persona del sector.
"""

import argparse
import hashlib
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pipequote.contracts import ExtractionResult
from pipequote.contracts.enums import AttributeCode, Category, Criticality, Verdict
from pipequote.contracts.extraction import Evidence, ExtractedAttribute, ExtractedItem
from pipequote.domain.compatibility import evaluate
from pipequote.domain.extraction_metrics import interval
from pipequote.domain.knowledge import Knowledge, rule_applies
from pipequote.domain.normalization import normalize_request
from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.seed import seed
from pipequote.services.demo import TERMS
from pipequote.services.evaluation import search

_ROOT = Path(__file__).parents[3]
_REPORTS = _ROOT / "evaluation/reports"
_CHANGES = 2
"""Valores distintos que se prueban por cada dato crítico."""

# Lo que docs/05, §5 permite deducir de otro dato: omitirlo no deja el pedido incompleto.
_DEDUCIBLE = {
    (Category.VALVE, AttributeCode.ENDS),
    (Category.TEE, AttributeCode.NPS_2),
}
_SIZES = (AttributeCode.NPS, AttributeCode.NPS_2)

type Values = Mapping[AttributeCode, str]
type Written = Sequence[tuple[AttributeCode, str]]


@contextmanager
def demo_catalog() -> Iterator[sqlite3.Connection]:
    """Catálogo de demostración en memoria."""
    with closing(connect(":memory:")) as connection:
        migrate(connection)
        seed(connection, _ROOT / "data")
        yield connection


# Comparación de una partida ---------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """Productos encontrados para una partida, por dictamen."""

    verdicts: Mapping[int, Verdict]

    @property
    def exact(self) -> frozenset[int]:
        return frozenset(p for p, verdict in self.verdicts.items() if verdict is Verdict.EXACT)


def match_items(
    connection: sqlite3.Connection, items: Sequence[ExtractedItem], knowledge: Knowledge
) -> list[Outcome]:
    """Normaliza y compara partidas sueltas, sin guardar nada."""
    extraction = ExtractionResult(
        request_id=1, items=list(items), requirements=[], unparsed_fragments=[]
    )
    outcomes = []
    for line in normalize_request(extraction, knowledge).lines:
        found = search(connection, line, TERMS)
        results = evaluate(line, found, knowledge).results if found else []
        outcomes.append(Outcome({result.product_id: result.verdict for result in results}))
    return outcomes


def written_item(ref: str, category: Category | None, values: Written) -> ExtractedItem:
    """Partida con esos datos tal como están escritos. Las citas no intervienen en el dictamen."""
    return ExtractedItem(
        item_ref=ref,
        category=category,
        description_raw="pedido de prueba",
        quantity_raw=None,
        uom_raw=None,
        attributes=[
            ExtractedAttribute(
                code=code, value_raw=raw, evidence=Evidence(block_id="P1-B01", quote=raw)
            )
            for code, raw in values
        ],
    )


# Pedidos construidos desde el catálogo ----------------------------------------------------------


@dataclass(frozen=True)
class _Request:
    kind: str
    category: Category
    values: Values
    """Valores del catálogo. Se escriben con un alias antes de pasar por el programa."""
    product_id: int
    expected: frozenset[int]


@dataclass
class MatchScore:
    requests: int = 0
    with_exact: int = 0
    """Pedidos que tienen algún producto exacto."""
    false_exact: int = 0
    missed_exact: int = 0
    comparisons: int = 0
    not_found: int = 0
    """Pedidos cuyo producto de origen no apareció entre los candidatos."""

    def add(self, request: _Request, outcome: Outcome) -> None:
        self.requests += 1
        self.comparisons += len(outcome.verdicts)
        self.with_exact += bool(request.expected)
        self.false_exact += bool(outcome.exact - request.expected)
        self.missed_exact += bool(request.expected - outcome.exact)
        self.not_found += request.product_id not in outcome.verdicts


def _pick(options: Sequence[str], *seed: object) -> str:
    """Elección repetible: sale de una huella, no de un generador aleatorio."""
    digest = hashlib.sha256("/".join(map(str, seed)).encode()).digest()
    return options[int.from_bytes(digest[:4]) % len(options)]


def _load_products(connection: sqlite3.Connection) -> dict[int, tuple[Category, Values]]:
    attributes: dict[int, dict[AttributeCode, str]] = defaultdict(dict)
    for number, code, value in connection.execute("SELECT * FROM product_attribute"):
        attributes[number][AttributeCode(code)] = value
    rows = connection.execute("SELECT product_id, category_code FROM product WHERE is_active = 1")
    return {number: (Category(category), attributes[number]) for number, category in rows}


def _requests(
    products: Mapping[int, tuple[Category, Values]], knowledge: Knowledge
) -> Iterator[_Request]:
    vocabulary: dict[AttributeCode, set[str]] = defaultdict(set)
    for (code, _), value in knowledge.aliases.items():
        vocabulary[code].add(value)
    for _, values in products.values():
        for code in _SIZES:
            if code in values:
                vocabulary[code].add(values[code])

    def required(category: Category, values: Values) -> list[AttributeCode]:
        return [
            rule.code
            for rule in knowledge.rules[category]
            if rule.criticality is Criticality.CRITICAL and rule_applies(rule, values)
        ]

    def equal(category: Category, values: Values) -> frozenset[int]:
        if not values.keys() >= set(required(category, values)):
            # Por ejemplo, una brida ciega cambiada a WN pasa a necesitar el schedule.
            return frozenset()
        return frozenset(
            number
            for number, (other, offered) in products.items()
            if other is category and all(offered.get(c) == v for c, v in values.items())
        )

    for number, (category, offered) in products.items():
        critical = required(category, offered)
        own = {code: offered[code] for code in critical}
        yield _Request("igual", category, own, number, equal(category, own))
        for code in critical:
            others = sorted(vocabulary[code] - {own[code]})
            for turn in range(_CHANGES):
                changed = own | {code: _pick(others, number, code, turn)}
                yield _Request("cambiado", category, changed, number, equal(category, changed))
            if (category, code) not in _DEDUCIBLE:
                rest = {key: value for key, value in own.items() if key is not code}
                yield _Request("incompleto", category, rest, number, frozenset())


def _write(
    values: Values, aliases: Mapping[tuple[AttributeCode, str], list[str]], seed: object
) -> Written:
    """Cada valor con uno de los alias registrados."""
    written = []
    for code, value in values.items():
        if code in _SIZES:
            size = value.removeprefix("NPS:").replace("-", " ")
            raw = _pick([f'{size}"', f"NPS {size}", f"{size} pulg"], seed, code)
        else:
            raw = _pick(aliases[code, value], seed, code)
        written.append((code, raw))
    return written


def measure(connection: sqlite3.Connection, knowledge: Knowledge) -> dict[str, MatchScore]:
    aliases: dict[tuple[AttributeCode, str], list[str]] = defaultdict(list)
    for (code, alias), value in sorted(knowledge.aliases.items()):
        aliases[code, value].append(alias)
    scores: dict[str, MatchScore] = defaultdict(MatchScore)
    for position, request in enumerate(_requests(_load_products(connection), knowledge)):
        item = written_item("I1", request.category, _write(request.values, aliases, position))
        [outcome] = match_items(connection, [item], knowledge)
        scores[request.kind].add(request, outcome)
    return scores


# Informe ----------------------------------------------------------------------------------------


def _rate(hits: int, total: int) -> str:
    limits = interval(hits, total)
    return f"{hits}/{total} ({limits[0]:.2%}–{limits[1]:.2%})" if limits else "–"


def render_matching(scores: Mapping[str, MatchScore], products: int, at: datetime) -> str:
    total = Counter[str]()
    for score in scores.values():
        total.update(vars(score))
    lines = [
        "# Evaluación del motor de compatibilidad",
        "",
        f"- Fecha: {at:%d/%m/%Y %H:%M} UTC",
        f"- {total['requests']} pedidos construidos a partir de {products} productos sintéticos; "
        f"{total['comparisons']} comparaciones de un pedido con un producto",
        "- La respuesta correcta se obtiene comparando textos en la tabla de productos, sin usar "
        "el motor.",
        "- Entre paréntesis, intervalo de Wilson del 95 %. Los pedidos salen de los mismos "
        "productos, así que no son independientes: la incertidumbre real es mayor.",
        "- **Comprueba que las reglas se aplican bien, no que sean técnicamente correctas.** "
        "Tampoco mide la lectura de los documentos.",
        "",
        "| Pedido | Falsos exactos | Exactos no reconocidos | Producto de origen no encontrado |",
        "|---|---|---|---|",
    ]
    names = {
        "igual": "Igual a un producto",
        "cambiado": "Con un dato crítico cambiado",
        "incompleto": "Sin un dato crítico",
    }
    for kind, name in names.items():
        score = scores[kind]
        lost = _rate(score.not_found, score.requests) if kind == "igual" else "–"
        lines.append(
            f"| {name} | {_rate(score.false_exact, score.requests)} | "
            f"{_rate(score.missed_exact, score.with_exact)} | {lost} |"
        )
    return "\n".join([*lines, ""])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mide el motor de compatibilidad.")
    parser.add_argument("--output", type=Path, default=_REPORTS)
    args = parser.parse_args(argv)
    with demo_catalog() as connection:
        scores = measure(connection, load_knowledge(connection))
    at = datetime.now(UTC)
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / f"{at:%Y-%m-%d}-compatibilidad.md"
    report = render_matching(scores, scores["igual"].requests, at)
    path.write_text(report, encoding="utf-8", newline="\n")
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
