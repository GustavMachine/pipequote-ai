"""Compara lo pedido con lo ofrecido, atributo por atributo (M06, docs/05).

El dictamen lo decide el peor resultado. No hay puntaje: muchas coincidencias no compensan una
discrepancia crítica.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from pipequote.contracts import CandidateSet, CompatibilityReport
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    CheckResult,
    Criticality,
    EquivalenceRelation,
    ExceptionCode,
    RequirementNature,
    StockStatus,
    Verdict,
    Verification,
)
from pipequote.contracts.matching import (
    AttributeCheck,
    Candidate,
    CandidateResult,
    NormalizedLine,
    NormalizedRequirement,
    RaisedException,
)
from pipequote.domain.exceptions import CATALOG
from pipequote.domain.knowledge import Equivalence, Knowledge, rule_applies
from pipequote.domain.review import verdict_exception

ENGINE_VERSION = "compat-1.0"

_PRESENTATION = (
    Verdict.EXACT,
    Verdict.REVIEW_REQUIRED,
    Verdict.INSUFFICIENT_DATA,
    Verdict.INCOMPATIBLE,
)


@dataclass(frozen=True)
class _Evaluation:
    candidate: Candidate
    verdict: Verdict
    checks: list[AttributeCheck]
    reasons: list[str]


def evaluate(
    line: NormalizedLine,
    found: CandidateSet,
    knowledge: Knowledge,
    requirements: Iterable[NormalizedRequirement] = (),
) -> CompatibilityReport:
    """Dictamen de cada candidato y excepciones que debe resolver una persona.

    `requirements` son los de la solicitud completa; aquí se usan los que alcanzan a la línea.
    """
    if line.category_code is None:
        raise ValueError("no se puede comparar una línea sin familia")
    if found.line_id != line.line_id:
        raise ValueError("los candidatos pertenecen a otra línea")
    if found.search.truncated:
        raise ValueError("búsqueda incompleta: amplía el límite antes de comparar")

    evaluations = [
        _evaluate_candidate(line, line.category_code, candidate, knowledge)
        for candidate in found.candidates
    ]
    evaluations.sort(key=_presentation_order)
    results = [
        CandidateResult(
            product_id=item.candidate.product_id,
            verdict=item.verdict,
            rank=rank,
            checks=item.checks,
            reasons=item.reasons,
        )
        for rank, item in enumerate(evaluations, start=1)
    ]
    return CompatibilityReport(
        line_id=line.line_id,
        engine_version=ENGINE_VERSION,
        results=results,
        exceptions=_raise_exceptions(line, results, requirements),
    )


def _evaluate_candidate(
    line: NormalizedLine, category: Category, candidate: Candidate, knowledge: Knowledge
) -> _Evaluation:
    mentioned = {attribute.code: attribute for attribute in line.attributes}
    requested = {
        code: attribute.norm_value
        for code, attribute in mentioned.items()
        if attribute.norm_value is not None
    }
    offered = candidate.attributes
    rules = {rule.code: rule for rule in knowledge.rules[category]}

    checks: list[AttributeCheck] = []
    for code in AttributeCode:
        rule = rules.get(code)
        is_critical = (
            rule is not None
            and rule.criticality is Criticality.CRITICAL
            and rule_applies(rule, requested, offered)
        )
        if not is_critical and code not in mentioned:
            continue
        # Todo lo que el cliente pidió se controla, aunque la familia no lo contemple.
        result, equivalence = _compare(
            code, requested.get(code), offered.get(code), category, offered, knowledge.equivalences
        )
        is_match = result is CheckResult.MATCH
        checks.append(
            AttributeCheck(
                attribute_code=code,
                criticality=Criticality.CRITICAL if is_critical else Criticality.CONTROLLED,
                # Al coincidir se muestra la escritura del catálogo (difiere solo en la marca).
                requested=offered[code] if is_match else requested.get(code),
                offered=offered.get(code),
                result=result,
                equivalence_id=equivalence.equivalence_id if equivalence else None,
            )
        )

    inferred = [
        code
        for code, attribute in mentioned.items()
        if attribute.verification is Verification.INFERRED
    ]
    return _Evaluation(
        candidate, _verdict(checks, bool(inferred)), checks, _explain(checks, inferred)
    )


# Comparación de un atributo ---------------------------------------------------------------------


def _compare(
    code: AttributeCode,
    requested: str | None,
    offered: str | None,
    category: Category,
    product: Mapping[AttributeCode, str],
    equivalences: Iterable[Equivalence],
) -> tuple[CheckResult, Equivalence | None]:
    if requested is None or offered is None:
        return CheckResult.UNKNOWN, None
    if requested == offered:
        return CheckResult.MATCH, None
    if code is AttributeCode.BRAND and requested.casefold() == offered.casefold():
        return CheckResult.MATCH, None
    if relation := _find_relation(code, requested, offered, category, product, equivalences):
        if relation.relation is EquivalenceRelation.EQUIVALENT:
            return CheckResult.EQUIVALENT, relation
        return CheckResult.MISMATCH, relation
    if _system(requested) == _system(offered):
        return CheckResult.MISMATCH, None
    return CheckResult.NOT_COMPARABLE, None


def _system(value: str) -> str:
    """Sistema de designación: `CLASS` en `CLASS:150`; vacío en valores propios como `RF`."""
    system, separator, _ = value.partition(":")
    return system if separator else ""


def _find_relation(
    code: AttributeCode,
    requested: str,
    offered: str,
    category: Category,
    product: Mapping[AttributeCode, str],
    equivalences: Iterable[Equivalence],
) -> Equivalence | None:
    """Relación aplicable. Si hubiera una a favor y otra en contra, prevalece la que bloquea."""
    facts = {"category": category.value, **{key.value: value for key, value in product.items()}}
    applicable = [
        item
        for item in equivalences
        if (item.attribute_code, item.requested, item.offered) == (code, requested, offered)
        and all(facts.get(key) in values for key, values in item.conditions.items())
    ]
    return min(
        applicable,
        key=lambda item: (item.relation is EquivalenceRelation.EQUIVALENT, item.equivalence_id),
        default=None,
    )


# Dictamen ---------------------------------------------------------------------------------------


def _verdict(checks: list[AttributeCheck], has_inferred: bool) -> Verdict:
    critical = {check.result for check in checks if check.criticality is Criticality.CRITICAL}
    if CheckResult.MISMATCH in critical:
        return Verdict.INCOMPATIBLE
    if CheckResult.UNKNOWN in critical:
        return Verdict.INSUFFICIENT_DATA
    if has_inferred or any(check.result is not CheckResult.MATCH for check in checks):
        return Verdict.REVIEW_REQUIRED
    return Verdict.EXACT


def _explain(checks: list[AttributeCheck], inferred: list[AttributeCode]) -> list[str]:
    reasons = []
    for check in checks:
        match check.result:
            case CheckResult.MATCH:
                continue
            case CheckResult.UNKNOWN:
                side = "la solicitud" if check.requested is None else "el catálogo"
                text = f"falta o no se entiende en {side}"
            case CheckResult.EQUIVALENT:
                text = f"equivalencia aprobada n.º {check.equivalence_id}; requiere aceptación"
            case CheckResult.NOT_COMPARABLE:
                text = "designaciones de sistemas distintos sin equivalencia aprobada"
            case CheckResult.MISMATCH:
                text = f"se pidió {check.requested} y se ofrece {check.offered}"
        reasons.append(f"{check.attribute_code}: {text}")
    reasons += [f"{code}: valor inferido, no escrito de forma literal" for code in inferred]
    return reasons


def _presentation_order(item: _Evaluation) -> tuple[int, int, int, bool, str]:
    settled = {CheckResult.MATCH, CheckResult.EQUIVALENT}

    def differences(criticality: Criticality) -> int:
        return sum(
            check.criticality is criticality and check.result not in settled
            for check in item.checks
        )

    stock = item.candidate.stock
    is_available = stock.status is StockStatus.KNOWN and bool(stock.quantity_e3)
    return (
        _PRESENTATION.index(item.verdict),
        differences(Criticality.CRITICAL),
        differences(Criticality.CONTROLLED),
        not is_available,
        item.candidate.sku,
    )


# Excepciones ------------------------------------------------------------------------------------


def _raise_exceptions(
    line: NormalizedLine,
    results: list[CandidateResult],
    requirements: Iterable[NormalizedRequirement],
) -> list[RaisedException]:
    found = verdict_exception([result.verdict for result in results])
    codes = [found] if found else []
    if any(
        requirement.nature is RequirementNature.CONSTRAINT
        and requirement.attribute_code is None
        and line.line_id in requirement.line_ids
        for requirement in requirements
    ):
        codes.append(ExceptionCode.REQUIREMENT_UNMET)
    return [
        RaisedException(
            code=code, is_blocking=CATALOG[code].is_blocking, owner_role=CATALOG[code].owner
        )
        for code in codes
    ]
