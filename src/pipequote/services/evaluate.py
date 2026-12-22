"""Mide la extracción contra casos anotados y escribe un informe (docs/11, §2).

Uso:
  python -m pipequote.services.evaluate                    reglas sin IA, sin red ni costo
  python -m pipequote.services.evaluate --live             modelo base; gasta saldo de la API
  python -m pipequote.services.evaluate --live --model gpt-6.1-terra --budget-usd 3
  python -m pipequote.services.evaluate --set holdout …    conjunto de reserva

Las respuestas en vivo se guardan en `data/local/evaluation`: repetir la medición no las vuelve a
pagar mientras no cambien el caso, el prompt, el esquema ni el esfuerzo de razonamiento.
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import ExceptionCode, LlmOutcome
from pipequote.domain.baseline import extract_with_rules
from pipequote.domain.extraction_check import CheckedExtraction, check_extraction
from pipequote.domain.extraction_metrics import (
    Expected,
    Score,
    Tally,
    interval,
    pair_items,
    score_extraction,
)
from pipequote.domain.knowledge import Knowledge
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.gold import GOLD, GoldCase, GoldError, load_cases
from pipequote.infrastructure.llm import (
    ExtractionInput,
    Extractor,
    LlmSettings,
    ModelReply,
    ModelUnavailableError,
    Usage,
    build_input,
    load_settings,
)
from pipequote.infrastructure.llm.openai_client import OpenAiExtractor
from pipequote.infrastructure.llm.prompt import PROMPT_VERSION
from pipequote.services.evaluate_matching import demo_catalog, match_items, written_item
from pipequote.services.extraction import outcome_of, read_reply, reply_cost_e6

_ROOT = Path(__file__).parents[3]
_CACHE = _ROOT / "data/local/evaluation"
_REPORTS = _ROOT / "evaluation/reports"
RULES = "reglas"
_WORKERS = 4


@dataclass(frozen=True)
class CaseResult:
    """`checked` nulo: no hubo respuesta utilizable y todo lo anotado cuenta como no encontrado."""

    case: GoldCase
    checked: CheckedExtraction | None
    reply: ModelReply | None = None


@dataclass
class Impact:
    """Qué cambia en el dictamen al usar los datos leídos en lugar de los anotados."""

    items: int = 0
    with_exact: int = 0
    """Partidas anotadas con algún producto exacto."""
    false_exact: int = 0
    lost_exact: int = 0
    not_found: int = 0
    """Partidas cuyo producto exacto ni siquiera aparece entre los candidatos."""


@dataclass
class Report:
    extractor: str
    case_set: str
    effort: str | None
    results: list[CaseResult]
    score: Score = field(default_factory=Score)
    by_group: dict[str, Score] = field(default_factory=lambda: defaultdict(Score))
    impact: Impact = field(default_factory=Impact)


type Ask = Callable[[ExtractionInput], ModelReply]


class CachedModel:
    """Reutiliza respuestas guardadas y no empieza una llamada que pueda pasarse del límite."""

    def __init__(
        self,
        extractor: Extractor,
        settings: LlmSettings,
        model: str,
        budget_e6: int,
        directory: Path,
    ) -> None:
        self._extractor = extractor
        self._settings = settings
        self._model = model
        self._left_e6 = budget_e6
        self._directory = directory
        self._lock = Lock()
        self.paid_e6 = 0

    def ask(self, request: ExtractionInput) -> ModelReply:
        effort = self._settings.reasoning_effort
        path = self._directory / f"{self._model}-{effort}-{request.full_hash}.json"
        if path.exists():
            return _load_reply(path)
        worst = self._settings.worst_case_e6(self._model, request.size)
        with self._lock:
            if worst > self._left_e6:
                raise ModelUnavailableError("se alcanzó el límite de gasto de esta evaluación")
            self._left_e6 -= worst
        # Si la llamada falla se da por gastado el máximo: pudo haberse cobrado.
        reply = self._extractor.extract(request, self._model)
        cost = reply_cost_e6(self._settings, reply)
        if cost is not None:
            with self._lock:
                self._left_e6 += worst - cost
                self.paid_e6 += cost
        self._directory.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(reply), ensure_ascii=False), encoding="utf-8")
        return reply


def _load_reply(path: Path) -> ModelReply:
    raw = json.loads(path.read_text(encoding="utf-8"))
    usage = Usage(**raw.pop("usage")) if raw["usage"] else raw.pop("usage")
    return ModelReply(**raw, usage=usage)


def run_rules(cases: Sequence[GoldCase], knowledge: Knowledge) -> list[CaseResult]:
    results = []
    for case in cases:
        texts = {block.block_id: block.text for block in case.blocks}
        results.append(
            CaseResult(case, check_extraction(extract_with_rules(texts, knowledge), texts))
        )
    return results


def run_model(cases: Sequence[GoldCase], ask: Ask) -> list[CaseResult]:
    """Un solo intento por caso: mide al modelo, no al escalamiento."""

    def run(case: GoldCase) -> CaseResult:
        request = build_input(case.blocks)
        reply = ask(request)
        texts = {block.block_id: block.text for block in case.blocks}
        return CaseResult(case, read_reply(request, reply.text, texts), reply)

    with ThreadPoolExecutor(_WORKERS) as pool:
        return list(pool.map(run, cases))


def build_report(
    extractor: str,
    case_set: str,
    effort: str | None,
    results: list[CaseResult],
    connection: sqlite3.Connection,
    knowledge: Knowledge,
) -> Report:
    report = Report(extractor, case_set, effort, results)
    for result in results:
        if result.checked is not None:
            payload = result.checked.payload
        else:
            payload = extract_with_rules({}, knowledge)  # vacía
        score = score_extraction(payload, result.case.expected, knowledge)
        report.score.add(score)
        report.by_group[result.case.group].add(score)
        add_impact(report.impact, payload, result.case.expected, connection, knowledge)
    return report


def add_impact(
    impact: Impact,
    payload: ExtractionPayload,
    expected: Expected,
    connection: sqlite3.Connection,
    knowledge: Knowledge,
) -> None:
    annotated = [
        written_item(
            f"I{number}",
            item.category,
            [(code, raw) for code, raws in item.attributes.items() for raw in raws],
        )
        for number, item in enumerate(expected.items, start=1)
    ]
    right = match_items(connection, annotated, knowledge)
    read = match_items(connection, payload.items, knowledge)
    pairs = pair_items(payload, expected, knowledge)
    for position, outcome in enumerate(read):
        allowed = right[pairs[position]].exact if position in pairs else frozenset()
        impact.false_exact += bool(outcome.exact - allowed)
    found_for = {wanted: found for found, wanted in pairs.items()}
    for position, outcome in enumerate(right):
        impact.items += 1
        if not outcome.exact:
            continue
        impact.with_exact += 1
        mine = read[found_for[position]] if position in found_for else None
        impact.lost_exact += mine is None or not outcome.exact <= mine.exact
        impact.not_found += mine is None or not outcome.exact <= mine.verdicts.keys()


# Informe ----------------------------------------------------------------------------------------


def _rate(hits: int, total: int) -> str:
    limits = interval(hits, total)
    if limits is None:
        return "–"
    return f"{hits / total:.3f} ({hits}/{total}; {limits[0]:.3f}–{limits[1]:.3f})"


def _row(name: str, tally: Tally) -> str:
    precision = _rate(tally.correct, tally.extracted)
    return f"| {name} | {precision} | {_rate(tally.correct, tally.annotated)} |"


_HEADER = ["| | Precisión | Recuperación |", "|---|---|---|"]


def render_report(report: Report, knowledge: Knowledge, settings: LlmSettings, at: datetime) -> str:
    outcomes = Counter(outcome_of(result.checked) for result in report.results)
    issues = Counter(
        issue.code for result in report.results if result.checked for issue in result.checked.issues
    )
    is_model = report.extractor != RULES
    lines = [
        f"# Evaluación: {report.extractor}, conjunto «{report.case_set}»",
        "",
        f"- Fecha: {at:%d/%m/%Y %H:%M} UTC",
        f"- Casos: {len(report.results)}, con {report.score.items.annotated} partidas anotadas",
        f"- Prompt: {PROMPT_VERSION}; razonamiento: {report.effort}"
        if is_model
        else "- Sin IA: alias y expresiones regulares",
        "- Se mide lo que queda después de descartar los datos sin respaldo.",
        "- Entre paréntesis, aciertos/total e intervalo de Wilson del 95 %. Los datos de un mismo "
        "correo no son independientes: la incertidumbre real es mayor.",
    ]
    if report.case_set == "tuning":
        lines.append(
            "- **Casos sintéticos de plantilla, usados para ajustar.** No predicen el rendimiento "
            "con correos reales."
        )
    if not is_model:
        lines.append(
            "- Las plantillas usan el mismo vocabulario de alias que estas reglas, lo que las "
            "favorece."
        )
    lines += ["", "## Resultado", "", *_HEADER]
    lines.append(_row("Partidas", report.score.items))
    lines.append(_row("Campos críticos", report.score.critical(knowledge)))
    lines.append(_row("Todos los campos", report.score.total()))
    lines.append(_row("Requisitos con alcance correcto", report.score.requirements))
    lines += ["", "## Efecto en el dictamen", "", *_impact_lines(report.impact)]
    lines += ["", "## Campos críticos por tipo de documento", "", *_HEADER]
    lines += [
        _row(group, score.critical(knowledge)) for group, score in sorted(report.by_group.items())
    ]
    lines += ["", "## Todos los campos por familia", "", *_HEADER]
    categories = sorted({key[0] for key in report.score.fields}, key=lambda c: str(c or "~"))
    for category in categories:
        keys = [key for key in report.score.fields if key[0] is category]
        lines.append(_row(str(category or "Otra"), report.score.total(keys)))
    lines += ["", "## Por campo", "", *_HEADER]
    for name in sorted({key[1] for key in report.score.fields}):
        keys = [key for key in report.score.fields if key[1] == name]
        lines.append(_row(f"`{name}`", report.score.total(keys)))
    lines += [
        "",
        "## Respuestas",
        "",
        f"- Sin avisos de respaldo: {outcomes[LlmOutcome.OK]}; con datos descartados: "
        f"{outcomes[LlmOutcome.EVIDENCE_ERROR]}; inservibles: {outcomes[LlmOutcome.SCHEMA_ERROR]}",
        f"- Datos descartados: {issues[ExceptionCode.EVIDENCE_NOT_FOUND]}",
        f"- Textos sin interpretar: {issues[ExceptionCode.UNREFERENCED_ROW]}",
    ]
    if is_model:
        lines += _cost_lines(report.results, settings)
    lines += ["", "## Casos con errores", "", *_failures(report.results, knowledge), ""]
    return "\n".join(lines)


def _impact_lines(impact: Impact) -> list[str]:
    return [
        "Compara el dictamen obtenido con los datos leídos y con los anotados, usando el mismo "
        "motor y el catálogo de demostración.",
        "",
        f"- Falsos exactos: {impact.false_exact} en {impact.items} partidas anotadas",
        f"- Exactos que dejan de reconocerse: {_rate(impact.lost_exact, impact.with_exact)}",
        f"- Exactos que no aparecen entre los candidatos: "
        f"{_rate(impact.not_found, impact.with_exact)}",
    ]


def _cost_lines(results: Sequence[CaseResult], settings: LlmSettings) -> list[str]:
    replies = [result.reply for result in results if result.reply is not None]
    costs = [cost for r in replies if (cost := reply_cost_e6(settings, r)) is not None]
    latencies = sorted(r.latency_ms for r in replies if r.latency_ms is not None)
    usages = [r.usage for r in replies if r.usage is not None]
    if not costs or not latencies or not usages:
        return []
    count = len(usages)
    return [
        f"- Costo: USD {sum(costs) / 1e6:.4f} en total, "
        f"{sum(costs) / len(costs) / 1e6:.6f} por caso",
        f"- Tokens por caso: {sum(u.input_tokens for u in usages) / count:.0f} de entrada, "
        f"{sum(u.output_tokens for u in usages) / count:.0f} de salida, de ellos "
        f"{sum(u.reasoning_tokens for u in usages) / count:.0f} de razonamiento",
        f"- Duración: mediana {latencies[len(latencies) // 2] / 1000:.1f} s, "
        f"máxima {latencies[-1] / 1000:.1f} s",
    ]


def _failures(results: Sequence[CaseResult], knowledge: Knowledge) -> list[str]:
    lines = []
    for result in results:
        if result.checked is None:
            lines.append(f"- `{result.case.case_id}`: respuesta inservible")
            continue
        score = score_extraction(result.checked.payload, result.case.expected, knowledge)
        wrong: Mapping[str, Tally] = {
            f"{category or 'otra'}.{name}": tally
            for (category, name), tally in score.fields.items()
            if tally.extra or tally.missed
        }
        notes = [f"{name} (+{t.extra} −{t.missed})" for name, t in sorted(wrong.items())]
        if score.requirements.extra or score.requirements.missed:
            notes.append(f"requisitos (+{score.requirements.extra} −{score.requirements.missed})")
        if notes:
            lines.append(f"- `{result.case.case_id}`: {', '.join(notes)}")
    return lines or ["Ninguno."]


def main(argv: Sequence[str] | None = None) -> int:
    with demo_catalog() as connection:
        return _run(argv, connection)


def _run(argv: Sequence[str] | None, connection: sqlite3.Connection) -> int:
    parser = argparse.ArgumentParser(description="Mide la extracción contra casos anotados.")
    parser.add_argument("--set", choices=("tuning", "holdout"), default="tuning")
    parser.add_argument("--live", action="store_true", help="usa la API de OpenAI y gasta saldo")
    parser.add_argument("--model", help="por omisión, el modelo base de config/models.toml")
    parser.add_argument("--budget-usd", type=float, default=0.5, help="gasto máximo")
    parser.add_argument("--output", type=Path, default=_REPORTS)
    args = parser.parse_args(argv)

    settings, knowledge = load_settings(), load_knowledge(connection)
    model = args.model or settings.base_model
    try:
        cases = load_cases(GOLD / args.set)
        if not cases:
            print(f"No hay casos en {GOLD / args.set}", file=sys.stderr)
            return 1
        if args.live:
            if model not in settings.prices:
                parser.error(f"falta el precio de {model} en config/models.toml")
            cached = CachedModel(
                OpenAiExtractor(settings), settings, model, int(args.budget_usd * 1e6), _CACHE
            )
            results = run_model(cases, cached.ask)
            print(f"Gastado ahora: USD {cached.paid_e6 / 1e6:.4f}")
        else:
            results = run_rules(cases, knowledge)
    except (GoldError, ModelUnavailableError) as error:
        print(f"No se pudo completar: {error}", file=sys.stderr)
        return 1

    name = model if args.live else RULES
    effort = settings.reasoning_effort if args.live else None
    report = build_report(name, args.set, effort, results, connection, knowledge)
    at = datetime.now(UTC)
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / f"{at:%Y-%m-%d}-{args.set}-{name}.md"
    path.write_text(render_report(report, knowledge, settings, at), encoding="utf-8", newline="\n")
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
