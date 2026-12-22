"""Qué le falta a una línea para poder cotizarse y quién puede resolverlo (M07, docs/07).

Las excepciones se deducen del estado de la línea, no se apagan a mano: solo desaparecen cuando
una decisión o una corrección elimina su causa.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pipequote.contracts.enums import (
    AttributeCode,
    Currency,
    DecisionType,
    ExceptionCode,
    LineType,
    PriceStatus,
    Role,
    StockStatus,
    Uom,
    Verdict,
)
from pipequote.contracts.matching import AttributeConflict, NormalizedLine, PriceInfo, StockInfo
from pipequote.domain.exceptions import Finding


@dataclass(frozen=True)
class CandidateState:
    candidate_id: int
    product_id: int
    verdict: Verdict
    is_rejected: bool
    description: str
    uom: Uom
    price: PriceInfo
    stock: StockInfo


@dataclass(frozen=True)
class LineState:
    """Todo lo que determina si la línea se puede cotizar.

    `missing` son atributos críticos sin valor, `conflicts` los que tienen fuentes que se
    contradicen y `unmet_requirements` las condiciones del cliente que nadie ha confirmado.
    """

    line: NormalizedLine
    candidates: Sequence[CandidateState] = ()
    missing: Sequence[AttributeCode] = ()
    conflicts: Sequence[AttributeConflict] = ()
    unmet_requirements: Sequence[str] = ()
    chosen_candidate_id: int | None = None
    manual_price_e4: int | None = None
    discount_bp: int = 0
    discount_limit_bp: int = 0
    is_excluded: bool = False


def verdict_exception(verdicts: Sequence[Verdict]) -> ExceptionCode | None:
    """Excepción que corresponde al mejor dictamen. `None` solo con un único producto exacto."""
    if verdicts.count(Verdict.EXACT) == 1:
        return None
    if Verdict.EXACT in verdicts:
        return ExceptionCode.MULTIPLE_EXACT
    if Verdict.REVIEW_REQUIRED in verdicts:
        return ExceptionCode.TECHNICAL_REVIEW
    if Verdict.INSUFFICIENT_DATA in verdicts:
        return ExceptionCode.MISSING_ATTRIBUTE
    return ExceptionCode.NO_CANDIDATE


def selected_candidate(state: LineState) -> CandidateState | None:
    """El que eligió una persona o, si nadie ha elegido, el único exacto."""
    if state.chosen_candidate_id is not None:
        wanted = [c for c in state.candidates if c.candidate_id == state.chosen_candidate_id]
    else:
        wanted = [c for c in state.candidates if c.verdict is Verdict.EXACT and not c.is_rejected]
    return wanted[0] if len(wanted) == 1 else None


def assess_line(state: LineState, currency: Currency) -> list[Finding]:
    if state.is_excluded:
        return []
    line = state.line
    findings: list[Finding] = []
    if state.conflicts:
        conflicts = [conflict.model_dump(mode="json") for conflict in state.conflicts]
        findings.append(_finding(ExceptionCode.SOURCE_CONFLICT, conflicts=conflicts))

    gaps = [str(code) for code in state.missing]
    gaps += ["quantity"] if line.quantity_e3 is None else []
    gaps += ["uom"] if line.uom is None else []
    product = None
    if line.line_type is LineType.PRODUCT:
        gaps += ["category"] if line.category_code is None else []
        product = selected_candidate(state)
        if product is None and _was_searched(line):
            code = verdict_exception([c.verdict for c in state.candidates if not c.is_rejected])
            if code is ExceptionCode.MISSING_ATTRIBUTE:
                # Un conflicto también deja el dato pendiente, pero ya tiene su propia excepción.
                gaps = gaps or ([] if state.conflicts else ["catalog"])
            else:
                # Sin código, lo elegido ya no está en el catálogo: no se toma otro por su cuenta.
                findings.append(Finding(code or ExceptionCode.NO_CANDIDATE))
    if gaps:
        findings.append(_finding(ExceptionCode.MISSING_ATTRIBUTE, fields=gaps))
    if state.unmet_requirements:
        findings.append(
            _finding(ExceptionCode.REQUIREMENT_UNMET, requirements=list(state.unmet_requirements))
        )

    if product is not None:
        findings += _assess_product(line, product, state.manual_price_e4, currency)
    elif line.line_type is LineType.SERVICE and state.manual_price_e4 is None:
        findings.append(Finding(ExceptionCode.NO_PRICE))
    findings += assess_discount(state.discount_bp, state.discount_limit_bp)
    return findings


def assess_discount(discount_bp: int, limit_bp: int) -> list[Finding]:
    if discount_bp <= limit_bp:
        return []
    detail = {"discount_bp": discount_bp, "limit_bp": limit_bp}
    return [Finding(ExceptionCode.DISCOUNT_OVER_LIMIT, detail)]


def _was_searched(line: NormalizedLine) -> bool:
    """Sin familia o sin diámetro no hay búsqueda, y no cabe decir que no existe producto."""
    return line.category_code is not None and any(
        attribute.code is AttributeCode.NPS and attribute.norm_value is not None
        for attribute in line.attributes
    )


def _assess_product(
    line: NormalizedLine, product: CandidateState, manual_price_e4: int | None, currency: Currency
) -> list[Finding]:
    findings = []
    has_same_uom = line.uom is product.uom
    if line.uom is not None and not has_same_uom:
        findings.append(
            _finding(ExceptionCode.UOM_MISMATCH, requested=line.uom, offered=product.uom)
        )

    price = product.price
    if manual_price_e4 is None:
        if price.status is PriceStatus.MISSING:
            findings.append(Finding(ExceptionCode.NO_PRICE))
        elif price.status is PriceStatus.EXPIRED:
            findings.append(_finding(ExceptionCode.PRICE_EXPIRED, valid_to=str(price.valid_to)))
        elif price.currency is not currency:
            findings.append(_finding(ExceptionCode.CURRENCY_MISMATCH, currency=price.currency))

    stock = product.stock
    if stock.status is not StockStatus.KNOWN or stock.quantity_e3 is None:
        findings.append(Finding(ExceptionCode.STOCK_UNKNOWN))
    elif has_same_uom and line.quantity_e3 is not None and stock.quantity_e3 < line.quantity_e3:
        findings.append(_finding(ExceptionCode.STOCK_INSUFFICIENT, available_e3=stock.quantity_e3))
    return findings


def _finding(code: ExceptionCode, **detail: object) -> Finding:
    return Finding(code, detail)


# Permisos ---------------------------------------------------------------------------------------

CAN_CORRECT_DATA = frozenset({Role.SALES, Role.TECHNICAL})
CAN_SET_AMOUNTS = frozenset({Role.SALES, Role.APPROVER})
CAN_CONFIRM_REQUIREMENT = frozenset({Role.TECHNICAL})
CAN_APPROVE = frozenset({Role.APPROVER})
CAN_APPROVE_EQUIVALENCE = frozenset({Role.TECHNICAL})
CAN_PROPOSE_EXCLUSION = frozenset({Role.SALES, Role.TECHNICAL})

DECISION_ROLES: Mapping[DecisionType, frozenset[Role]] = {
    DecisionType.SELECT_PRODUCT: frozenset({Role.SALES, Role.TECHNICAL}),
    DecisionType.ACCEPT_SUBSTITUTE: frozenset({Role.TECHNICAL}),
    DecisionType.REJECT_CANDIDATE: frozenset({Role.SALES, Role.TECHNICAL}),
    DecisionType.SET_PRICE: CAN_SET_AMOUNTS,
    DecisionType.SET_DISCOUNT: CAN_SET_AMOUNTS,
    DecisionType.EXCLUDE: CAN_APPROVE,
}

# Dictamen que admite cada forma de elegir. Los demás no se pueden aceptar «de todos modos».
_REQUIRED_VERDICT = {
    DecisionType.SELECT_PRODUCT: Verdict.EXACT,
    DecisionType.ACCEPT_SUBSTITUTE: Verdict.REVIEW_REQUIRED,
}


def decision_problem(
    state: LineState, decision_type: DecisionType, candidate_id: int | None
) -> str | None:
    """Por qué esta decisión no tiene sentido en el estado actual de la línea, o `None`."""
    if state.is_excluded:
        return "la línea está excluida; hay que reincorporarla antes"
    if candidate_id is not None:
        candidate = next((c for c in state.candidates if c.candidate_id == candidate_id), None)
        if candidate is None:
            return "el candidato no pertenece a la evaluación vigente de esta línea"
        if decision_type is DecisionType.REJECT_CANDIDATE:
            return "el candidato ya estaba rechazado" if candidate.is_rejected else None
        if candidate.is_rejected:
            return "el candidato fue rechazado"
        required = _REQUIRED_VERDICT.get(decision_type)
        if required is not None and candidate.verdict is not required:
            return f"{decision_type} exige un dictamen {required}, y este es {candidate.verdict}"
    needs_product = decision_type in {DecisionType.SET_PRICE, DecisionType.SET_DISCOUNT}
    if (
        needs_product
        and state.line.line_type is LineType.PRODUCT
        and selected_candidate(state) is None
    ):
        return "primero hay que elegir el producto"
    return None
