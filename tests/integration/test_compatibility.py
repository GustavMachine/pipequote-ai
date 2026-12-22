"""Casos K1 a K12 de docs/05, §7, y propiedades del motor con las reglas reales."""

import sqlite3
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipequote.contracts import CandidateSet, CompatibilityReport
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    CheckResult,
    EquivalenceRelation,
    ExceptionCode,
    LineType,
    PriceStatus,
    RequirementKind,
    RequirementNature,
    Role,
    SearchStrategy,
    SourceType,
    StockStatus,
    Uom,
    Verdict,
    Verification,
)
from pipequote.contracts.matching import (
    Candidate,
    NormalizedAttribute,
    NormalizedLine,
    NormalizedRequirement,
    PriceInfo,
    SearchInfo,
    StockInfo,
)
from pipequote.domain.compatibility import evaluate
from pipequote.domain.knowledge import Equivalence, Knowledge
from pipequote.infrastructure.db.knowledge import load_knowledge

type Attributes = dict[str, str]
type Pair = tuple[Category, dict[str, str | None], Attributes]

FLANGE: Attributes = {
    "type": "WN",
    "nps": "NPS:4",
    "class": "CLASS:150",
    "schedule": "SCH:40",
    "material": "ASTM:A105",
    "face": "RF",
    "dim_std": "ASME:B16.5",
}
PIPE: Attributes = {
    "nps": "NPS:4",
    "schedule": "SCH:40",
    "material": "ASTM:A106-B",
    "manufacture": "SEAMLESS",
    "dim_std": "ASME:B36.10M",
}
VALVE: Attributes = {
    "type": "GATE",
    "nps": "NPS:4",
    "class": "CLASS:150",
    "material": "ASTM:A216-WCB",
    "ends": "FLG",
    "face": "RF",
    "trim": "API-TRIM:8",
    "design_std": "API:600",
}
ELBOW: Attributes = {
    "type": "90-LR",
    "nps": "NPS:4",
    "schedule": "SCH:40",
    "material": "ASTM:A234-WPB",
    "ends": "BW",
    "dim_std": "ASME:B16.9",
}
STD_IS_SCH40 = Equivalence(
    equivalence_id=7,
    attribute_code=AttributeCode.SCHEDULE,
    requested="WALL:STD",
    offered="SCH:40",
    relation=EquivalenceRelation.EQUIVALENT,
    conditions={"nps": frozenset({"NPS:4"})},
)


@pytest.fixture(scope="module")
def knowledge(_seeded_template: sqlite3.Connection) -> Knowledge:
    return load_knowledge(_seeded_template)


def without(attributes: Attributes, *names: str) -> Attributes:
    return {name: value for name, value in attributes.items() if name not in names}


def make_line(
    category: Category, attributes: dict[str, str | None], inferred: tuple[str, ...] = ()
) -> NormalizedLine:
    def verification(name: str, value: str | None) -> Verification:
        if value is None:
            return Verification.PENDING
        return Verification.INFERRED if name in inferred else Verification.VERIFIED

    return NormalizedLine(
        line_id=1,
        source_ref="I1",
        line_type=LineType.PRODUCT,
        category_code=category,
        description_raw="Partida",
        quantity_raw=None,
        quantity_e3=None,
        uom_raw=None,
        uom=None,
        attributes=[
            NormalizedAttribute(
                code=AttributeCode(name),
                raw_value="texto",
                norm_value=value,
                source_type=SourceType.USER,
                verification=verification(name, value),
                rule_id=None,
                block_id=None,
                quote=None,
            )
            for name, value in attributes.items()
        ],
    )


def make_candidates(*products: Attributes) -> CandidateSet:
    return CandidateSet(
        line_id=1,
        search=SearchInfo(
            strategy=SearchStrategy.ATTRIBUTES, filters={}, limit=50, truncated=False
        ),
        candidates=[
            Candidate(
                product_id=number,
                sku=f"SKU-{number:02d}",
                description="Producto",
                uom=Uom.EA,
                attributes={AttributeCode(name): value for name, value in product.items()},
                price=PriceInfo(
                    status=PriceStatus.MISSING, currency=None, unit_price_e4=None, valid_to=None
                ),
                stock=StockInfo(status=StockStatus.UNKNOWN, quantity_e3=None, as_of=None),
                is_synthetic=True,
            )
            for number, product in enumerate(products, start=1)
        ],
    )


def compare(
    knowledge: Knowledge,
    category: Category,
    requested: dict[str, Any],
    *offered: Attributes,
    **options: Any,
) -> CompatibilityReport:
    return evaluate(make_line(category, requested, **options), make_candidates(*offered), knowledge)


def verdict(report: CompatibilityReport) -> Verdict:
    return report.results[0].verdict


def codes(report: CompatibilityReport) -> list[ExceptionCode]:
    return [raised.code for raised in report.exceptions]


def outcome(report: CompatibilityReport, name: str) -> CheckResult:
    return next(c.result for c in report.results[0].checks if c.attribute_code == name)


# Casos de referencia ----------------------------------------------------------------------------


def test_k1_identical_flange(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.FLANGE, FLANGE, FLANGE)
    assert verdict(report) is Verdict.EXACT
    assert report.exceptions == []
    assert report.results[0].reasons == []


@pytest.mark.parametrize(
    ("category", "base", "name", "requested", "offered"),
    [
        pytest.param(Category.FLANGE, FLANGE, "class", "CLASS:300", "CLASS:150", id="K2"),
        pytest.param(Category.FLANGE, FLANGE, "class", "CLASS:150", "CLASS:300", id="K3"),
        pytest.param(Category.FLANGE, FLANGE, "face", "RTJ", "RF", id="K8"),
        pytest.param(Category.ELBOW, ELBOW, "type", "90-LR", "90-SR", id="K9"),
    ],
)
def test_critical_mismatch(
    knowledge: Knowledge,
    category: Category,
    base: Attributes,
    name: str,
    requested: str,
    offered: str,
) -> None:
    report = compare(knowledge, category, {**base, name: requested}, {**base, name: offered})
    assert verdict(report) is Verdict.INCOMPATIBLE
    assert codes(report) == [ExceptionCode.NO_CANDIDATE]


def test_k4_valve_without_trim(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.VALVE, without(VALVE, "trim"), VALVE)
    assert verdict(report) is Verdict.INSUFFICIENT_DATA
    assert outcome(report, "trim") is CheckResult.UNKNOWN
    assert codes(report) == [ExceptionCode.MISSING_ATTRIBUTE]


def test_k5_std_without_approved_equivalence(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.PIPE, {**PIPE, "schedule": "WALL:STD"}, PIPE)
    assert verdict(report) is Verdict.REVIEW_REQUIRED
    assert outcome(report, "schedule") is CheckResult.NOT_COMPARABLE
    assert [(e.code, e.owner_role) for e in report.exceptions] == [
        (ExceptionCode.TECHNICAL_REVIEW, Role.TECHNICAL)
    ]


def test_k6_std_with_approved_equivalence_still_needs_review(knowledge: Knowledge) -> None:
    known = replace(knowledge, equivalences=(STD_IS_SCH40,))
    report = compare(known, Category.PIPE, {**PIPE, "schedule": "WALL:STD"}, PIPE)
    assert verdict(report) is Verdict.REVIEW_REQUIRED
    assert outcome(report, "schedule") is CheckResult.EQUIVALENT
    check = next(c for c in report.results[0].checks if c.attribute_code == "schedule")
    assert check.equivalence_id == 7


METRIC = {**FLANGE, "nps": "DN:100", "class": "PN:16", "dim_std": "EN:1092-1"}


def test_k7_metric_flange_is_not_comparable(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.FLANGE, METRIC, FLANGE)
    assert verdict(report) is Verdict.REVIEW_REQUIRED
    results = [check.result for check in report.results[0].checks]
    assert results.count(CheckResult.NOT_COMPARABLE) == 3


def test_k7_metric_flange_is_blocked_by_an_approved_record(knowledge: Knowledge) -> None:
    block = Equivalence(
        equivalence_id=8,
        attribute_code=AttributeCode.CLASS,
        requested="PN:16",
        offered="CLASS:150",
        relation=EquivalenceRelation.NOT_EQUIVALENT,
    )
    report = compare(replace(knowledge, equivalences=(block,)), Category.FLANGE, METRIC, FLANGE)
    assert verdict(report) is Verdict.INCOMPATIBLE


def test_k10_certificate_unknown_in_catalog(knowledge: Knowledge) -> None:
    requested = {**FLANGE, "certificate": "EN10204:3.1"}
    assert verdict(compare(knowledge, Category.FLANGE, requested, FLANGE)) is (
        Verdict.REVIEW_REQUIRED
    )
    assert verdict(compare(knowledge, Category.FLANGE, requested, requested)) is Verdict.EXACT


def test_k11_mismatch_has_priority_over_missing_data(knowledge: Knowledge) -> None:
    requested = {**without(VALVE, "trim"), "class": "CLASS:300"}
    assert verdict(compare(knowledge, Category.VALVE, requested, VALVE)) is Verdict.INCOMPATIBLE


def test_k12_two_brands(knowledge: Knowledge) -> None:
    offered = [{**FLANGE, "brand": brand} for brand in ("Nortubo Demo", "Valmark Demo")]
    report = compare(knowledge, Category.FLANGE, FLANGE, *offered)
    assert [result.verdict for result in report.results] == [Verdict.EXACT] * 2
    assert codes(report) == [ExceptionCode.MULTIPLE_EXACT]


# Otros comportamientos --------------------------------------------------------------------------


def test_requested_brand_is_controlled(knowledge: Knowledge) -> None:
    offered = [{**FLANGE, "brand": brand} for brand in ("Valmark Demo", "Nortubo Demo")]
    report = compare(knowledge, Category.FLANGE, {**FLANGE, "brand": "NORTUBO DEMO"}, *offered)
    assert [(result.product_id, result.verdict) for result in report.results] == [
        (2, Verdict.EXACT),
        (1, Verdict.REVIEW_REQUIRED),
    ]
    assert report.exceptions == []


@pytest.mark.parametrize("value", ["SCH:40", None])
def test_request_outside_the_family_rules_is_not_ignored(
    knowledge: Knowledge, value: str | None
) -> None:
    """Schedule en una brida SO: no es obligatorio, pero si el cliente lo pidió hay que verlo."""
    slip_on = {**without(FLANGE, "schedule"), "type": "SO"}
    assert verdict(compare(knowledge, Category.FLANGE, slip_on, slip_on)) is Verdict.EXACT
    report = compare(knowledge, Category.FLANGE, {**slip_on, "schedule": value}, slip_on)
    assert verdict(report) is Verdict.REVIEW_REQUIRED


def test_inferred_value_requires_review(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.FLANGE, FLANGE, FLANGE, inferred=("nps",))
    assert verdict(report) is Verdict.REVIEW_REQUIRED
    assert any("inferido" in reason for reason in report.results[0].reasons)


def test_equivalence_is_directed_and_conditional(knowledge: Knowledge) -> None:
    known = replace(knowledge, equivalences=(STD_IS_SCH40,))
    reverse = compare(known, Category.PIPE, PIPE, {**PIPE, "schedule": "WALL:STD"})
    assert outcome(reverse, "schedule") is CheckResult.NOT_COMPARABLE
    large = {**PIPE, "nps": "NPS:12"}
    other_size = compare(known, Category.PIPE, {**large, "schedule": "WALL:STD"}, large)
    assert outcome(other_size, "schedule") is CheckResult.NOT_COMPARABLE


def test_blocking_record_wins_over_favourable_one(knowledge: Knowledge) -> None:
    against = replace(STD_IS_SCH40, equivalence_id=99, relation=EquivalenceRelation.NOT_EQUIVALENT)
    for records in ((STD_IS_SCH40, against), (against, STD_IS_SCH40)):
        known = replace(knowledge, equivalences=records)
        report = compare(known, Category.PIPE, {**PIPE, "schedule": "WALL:STD"}, PIPE)
        assert verdict(report) is Verdict.INCOMPATIBLE


def test_unrepresented_requirement_blocks_even_an_exact_product(knowledge: Knowledge) -> None:
    def ask(nature: RequirementNature, lines: list[int]) -> list[ExceptionCode]:
        wanted = NormalizedRequirement(
            requirement_ref="Q1",
            nature=nature,
            kind=RequirementKind.OTHER,
            value_raw="NACE MR0175",
            block_id="B1",
            line_ids=lines,
            attribute_code=None,
        )
        line, found = make_line(Category.FLANGE, {**FLANGE}), make_candidates(FLANGE)
        return codes(evaluate(line, found, knowledge, [wanted]))

    assert ask(RequirementNature.CONSTRAINT, [1]) == [ExceptionCode.REQUIREMENT_UNMET]
    assert ask(RequirementNature.CONSTRAINT, [2]) == []
    assert ask(RequirementNature.COMMERCIAL, [1]) == []


def test_no_candidates(knowledge: Knowledge) -> None:
    report = compare(knowledge, Category.FLANGE, FLANGE)
    assert report.results == []
    assert codes(report) == [ExceptionCode.NO_CANDIDATE]


def test_incomplete_search_is_refused(knowledge: Knowledge) -> None:
    found = make_candidates(FLANGE)
    partial = found.model_copy(
        update={"search": found.search.model_copy(update={"truncated": True})}
    )
    with pytest.raises(ValueError, match="búsqueda incompleta"):
        evaluate(make_line(Category.FLANGE, {**FLANGE}), partial, knowledge)


# Propiedades ------------------------------------------------------------------------------------

ORDER = [
    Verdict.INCOMPATIBLE,
    Verdict.INSUFFICIENT_DATA,
    Verdict.REVIEW_REQUIRED,
    Verdict.EXACT,
]
SAMPLES = {
    Category.FLANGE: FLANGE,
    Category.PIPE: PIPE,
    Category.VALVE: VALVE,
    Category.ELBOW: ELBOW,
}
VALUES = st.sampled_from(["RF", "SYS:1", "SYS:2", "OTRO:1", None])


@st.composite
def perturbed_pairs(draw: st.DrawFn) -> Pair:
    """Un par casi idéntico con cambios aleatorios a ambos lados."""
    category = draw(st.sampled_from(sorted(SAMPLES)))
    names = st.sampled_from(sorted(SAMPLES[category]))
    requested: dict[str, str | None] = {**SAMPLES[category]}
    requested.update(draw(st.dictionaries(names, VALUES, max_size=3)))
    changes = draw(st.dictionaries(names, VALUES, max_size=3))
    offered = {**SAMPLES[category], **changes}
    return category, requested, {k: v for k, v in offered.items() if v is not None}


@given(perturbed_pairs(), st.data())
def test_a_critical_mismatch_is_always_incompatible(
    knowledge: Knowledge,
    pair: Pair,
    data: st.DataObject,
) -> None:
    category, requested, offered = pair
    name = data.draw(st.sampled_from(["nps", "material"]))  # críticos en todas las familias
    report = compare(knowledge, category, {**requested, name: "SYS:1"}, {**offered, name: "SYS:2"})
    assert verdict(report) is Verdict.INCOMPATIBLE


@given(perturbed_pairs(), st.data())
def test_losing_catalog_data_never_improves_to_exact(
    knowledge: Knowledge,
    pair: Pair,
    data: st.DataObject,
) -> None:
    category, requested, offered = pair
    before = verdict(compare(knowledge, category, requested, offered))
    name = data.draw(st.sampled_from(sorted(offered)))
    after = verdict(compare(knowledge, category, requested, without(offered, name)))
    assert after is not Verdict.EXACT or before is Verdict.EXACT


@given(st.sampled_from(sorted(SAMPLES)), st.data())
def test_losing_a_requested_critical_value_never_gives_exact(
    knowledge: Knowledge, category: Category, data: st.DataObject
) -> None:
    sample = SAMPLES[category]
    name = data.draw(st.sampled_from(sorted(sample)))
    for requested in (without(sample, name), {**sample, name: None}):
        assert verdict(compare(knowledge, category, requested, sample)) is not Verdict.EXACT


@given(perturbed_pairs())
def test_exact_means_identical(knowledge: Knowledge, pair: Pair) -> None:
    category, requested, offered = pair
    if verdict(compare(knowledge, category, requested, offered)) is Verdict.EXACT:
        assert requested.items() <= offered.items()


@given(perturbed_pairs(), perturbed_pairs(), st.randoms())
def test_order_does_not_matter(
    knowledge: Knowledge,
    first: Pair,
    second: Pair,
    random: Any,
) -> None:
    category, requested, offered = first
    found = make_candidates(offered, second[2], SAMPLES[category])
    names = list(requested)
    random.shuffle(names)
    shuffled = list(found.candidates)
    random.shuffle(shuffled)
    one = evaluate(make_line(category, requested), found, knowledge)
    two = evaluate(
        make_line(category, {name: requested[name] for name in names}),
        found.model_copy(update={"candidates": shuffled}),
        knowledge,
    )
    assert [(r.product_id, r.verdict, r.checks) for r in one.results] == [
        (r.product_id, r.verdict, r.checks) for r in two.results
    ]
    ranks = [ORDER.index(result.verdict) for result in one.results]
    assert ranks == sorted(ranks, reverse=True)
