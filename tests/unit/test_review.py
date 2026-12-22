"""Cada excepción aparece con su causa y no aparece sin ella."""

import re
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    Currency,
    DecisionType,
    ExceptionCode,
    LineType,
    PriceStatus,
    Role,
    SourceType,
    StockStatus,
    Uom,
    Verdict,
    Verification,
)
from pipequote.contracts.matching import (
    AttributeConflict,
    ConflictingValue,
    NormalizedAttribute,
    NormalizedLine,
    PriceInfo,
    StockInfo,
)
from pipequote.domain.exceptions import CATALOG
from pipequote.domain.review import (
    DECISION_ROLES,
    CandidateState,
    LineState,
    assess_line,
    decision_problem,
    selected_candidate,
)

NOW = datetime(2026, 12, 18, tzinfo=UTC)
SIZE = NormalizedAttribute(
    code=AttributeCode.NPS,
    raw_value='4"',
    norm_value="NPS:4",
    source_type=SourceType.USER,
    verification=Verification.VERIFIED,
    rule_id=None,
    block_id=None,
    quote=None,
)
LINE = NormalizedLine(
    line_id=1,
    source_ref="I1",
    line_type=LineType.PRODUCT,
    category_code=Category.PIPE,
    description_raw="Tubo",
    quantity_raw="10",
    quantity_e3=10_000,
    uom_raw="m",
    uom=Uom.M,
    attributes=[SIZE],
)
PRICE = PriceInfo(
    status=PriceStatus.VALID,
    currency=Currency.USD,
    unit_price_e4=10_000,
    valid_to=date(2026, 12, 31),
)
STOCK = StockInfo(status=StockStatus.KNOWN, quantity_e3=10_000, as_of=NOW)
EXACT = CandidateState(1, 10, Verdict.EXACT, False, "Tubo", Uom.M, PRICE, STOCK)
READY = LineState(LINE, [EXACT])
CONFLICT = AttributeConflict(
    line_id=1,
    attribute_code=AttributeCode.CLASS,
    values=[
        ConflictingValue(norm_value="CLASS:150", block_id="B1"),
        ConflictingValue(norm_value="CLASS:300", block_id="B2"),
    ],
)


def with_line(**changes: object) -> LineState:
    return replace(READY, line=LINE.model_copy(update=changes))


def with_candidate(**changes: object) -> LineState:
    return replace(READY, candidates=[replace(EXACT, **changes)])  # type: ignore[arg-type]


def with_price(**changes: object) -> LineState:
    return with_candidate(price=PRICE.model_copy(update=changes))


def with_stock(**changes: object) -> LineState:
    return with_candidate(stock=STOCK.model_copy(update=changes))


SERVICE = with_line(line_type=LineType.SERVICE, category_code=None, attributes=[])
CASES: dict[ExceptionCode, list[LineState]] = {
    ExceptionCode.SOURCE_CONFLICT: [replace(READY, conflicts=[CONFLICT])],
    ExceptionCode.MISSING_ATTRIBUTE: [
        with_line(quantity_e3=None),
        with_line(uom=None),
        with_line(category_code=None),
        replace(READY, missing=[AttributeCode.MATERIAL]),
        with_candidate(verdict=Verdict.INSUFFICIENT_DATA),
    ],
    ExceptionCode.NO_CANDIDATE: [
        replace(READY, candidates=[]),
        with_candidate(verdict=Verdict.INCOMPATIBLE),
        with_candidate(is_rejected=True),
        replace(READY, chosen_candidate_id=99),  # lo elegido se retiró del catálogo
    ],
    ExceptionCode.MULTIPLE_EXACT: [
        replace(READY, candidates=[EXACT, replace(EXACT, candidate_id=2)])
    ],
    ExceptionCode.TECHNICAL_REVIEW: [with_candidate(verdict=Verdict.REVIEW_REQUIRED)],
    ExceptionCode.REQUIREMENT_UNMET: [replace(READY, unmet_requirements=["NACE"])],
    ExceptionCode.UOM_MISMATCH: [with_line(uom=Uom.EA)],
    ExceptionCode.NO_PRICE: [
        with_price(status=PriceStatus.MISSING, currency=None, unit_price_e4=None),
        replace(SERVICE, candidates=[]),
    ],
    ExceptionCode.PRICE_EXPIRED: [with_price(status=PriceStatus.EXPIRED)],
    ExceptionCode.CURRENCY_MISMATCH: [with_price(currency=Currency.PEN)],
    ExceptionCode.DISCOUNT_OVER_LIMIT: [replace(READY, discount_bp=501, discount_limit_bp=500)],
    ExceptionCode.STOCK_UNKNOWN: [
        with_stock(status=StockStatus.UNKNOWN, quantity_e3=None, as_of=None),
        with_stock(status=StockStatus.STALE),
    ],
    ExceptionCode.STOCK_INSUFFICIENT: [with_stock(quantity_e3=9_999)],
}


@pytest.mark.parametrize(
    ("code", "state"), [(code, state) for code, states in CASES.items() for state in states]
)
def test_each_cause_raises_only_its_exception(code: ExceptionCode, state: LineState) -> None:
    assert [finding.code for finding in assess_line(state, Currency.USD)] == [code]


@pytest.mark.parametrize(
    "state",
    [
        READY,
        replace(READY, discount_bp=500, discount_limit_bp=500),
        replace(with_price(currency=Currency.PEN), manual_price_e4=10_000),
        replace(with_price(status=PriceStatus.EXPIRED), manual_price_e4=10_000),
        replace(with_candidate(verdict=Verdict.REVIEW_REQUIRED), chosen_candidate_id=1),
        replace(SERVICE, candidates=[], manual_price_e4=10_000),
        replace(CASES[ExceptionCode.SOURCE_CONFLICT][0], is_excluded=True),
    ],
)
def test_resolved_line_raises_nothing(state: LineState) -> None:
    assert assess_line(state, Currency.USD) == []


def test_conflict_is_not_reported_twice() -> None:
    state = replace(
        with_candidate(verdict=Verdict.INSUFFICIENT_DATA),
        conflicts=[CONFLICT],
    )
    assert [f.code for f in assess_line(state, Currency.USD)] == [ExceptionCode.SOURCE_CONFLICT]


def test_unsearched_line_does_not_claim_there_is_no_product() -> None:
    state = replace(with_line(attributes=[]), candidates=[], missing=[AttributeCode.NPS])
    assert [f.code for f in assess_line(state, Currency.USD)] == [ExceptionCode.MISSING_ATTRIBUTE]


def test_rejecting_one_of_two_exact_products_leaves_the_other() -> None:
    other = replace(EXACT, candidate_id=2)
    state = replace(READY, candidates=[replace(EXACT, is_rejected=True), other])
    assert selected_candidate(state) == other


# Documentación ----------------------------------------------------------------------------------


def section(root: Path, start: str, end: str) -> str:
    text = (root / "docs/07-excepciones-aprobacion.md").read_text(encoding="utf-8")
    return text.split(start)[1].split(end)[0]


def test_catalog_matches_documentation(root: Path) -> None:
    rows = re.findall(
        r"^\| `([A-Z_]+)` \|[^|]*\| (Sí|No) \| (\w+) \|", section(root, "## 2.", "## 3."), re.M
    )
    documented = {code: (blocks == "Sí", owner) for code, blocks, owner in rows}
    assert documented == {code: (p.is_blocking, p.owner) for code, p in CATALOG.items()}


# Permisos y coherencia --------------------------------------------------------------------------


def test_only_the_right_roles_decide() -> None:
    assert DECISION_ROLES[DecisionType.ACCEPT_SUBSTITUTE] == {Role.TECHNICAL}
    assert DECISION_ROLES[DecisionType.EXCLUDE] == {Role.APPROVER}
    assert Role.TECHNICAL not in DECISION_ROLES[DecisionType.SET_PRICE]


@pytest.mark.parametrize(
    ("verdict", "decision", "is_allowed"),
    [
        (Verdict.EXACT, DecisionType.SELECT_PRODUCT, True),
        (Verdict.REVIEW_REQUIRED, DecisionType.SELECT_PRODUCT, False),
        (Verdict.REVIEW_REQUIRED, DecisionType.ACCEPT_SUBSTITUTE, True),
        (Verdict.INCOMPATIBLE, DecisionType.ACCEPT_SUBSTITUTE, False),
        (Verdict.INSUFFICIENT_DATA, DecisionType.ACCEPT_SUBSTITUTE, False),
        (Verdict.INCOMPATIBLE, DecisionType.SELECT_PRODUCT, False),
    ],
)
def test_verdict_limits_what_can_be_chosen(
    verdict: Verdict, decision: DecisionType, is_allowed: bool
) -> None:
    assert (decision_problem(with_candidate(verdict=verdict), decision, 1) is None) is is_allowed


def test_incoherent_decisions_are_explained() -> None:
    unchosen = with_candidate(verdict=Verdict.REVIEW_REQUIRED)
    assert "elegir el producto" in (decision_problem(unchosen, DecisionType.SET_PRICE, None) or "")
    rejected = with_candidate(is_rejected=True)
    assert "rechazado" in (decision_problem(rejected, DecisionType.SELECT_PRODUCT, 1) or "")
    assert "no pertenece" in (decision_problem(READY, DecisionType.SELECT_PRODUCT, 99) or "")
    excluded = replace(READY, is_excluded=True)
    assert "excluida" in (decision_problem(excluded, DecisionType.SET_PRICE, None) or "")
