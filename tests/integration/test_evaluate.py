"""Casos anotados, línea base, métricas e informe de evaluación."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import AttributeCode, Category, LlmMode, RequirementKind
from pipequote.domain.baseline import extract_with_rules
from pipequote.domain.extraction_metrics import (
    Expected,
    ExpectedItem,
    ExpectedRequirement,
    Tally,
    interval,
    score_extraction,
)
from pipequote.domain.knowledge import Knowledge
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.gold import GOLD, GoldError, load_cases
from pipequote.infrastructure.llm import (
    ExtractionInput,
    ModelReply,
    ModelUnavailableError,
    Usage,
    build_input,
    load_settings,
)
from pipequote.infrastructure.synthetic.cases import render_cases
from pipequote.services import evaluate

SETTINGS = load_settings()
EMPTY = '{"items":[],"requirements":[],"unparsed_fragments":[]}'
BLOCKS = {
    "B1": "Las bridas con certificado 3.1. Incluir flete a obra.",
    "B2": 'Descripción: Brida WN 4" CL150 | Cant.: 6 | Und.: und',
    "B3": 'Descripción: Reducción concéntrica 6" x 4" | Cant.: 2 | Und.: pza',
}
FLANGE = ExpectedItem(
    Category.FLANGE,
    "6",
    "unidades",
    {
        AttributeCode.TYPE: ("weld neck",),
        AttributeCode.NPS: ("NPS 4",),
        AttributeCode.CLASS: ("150#",),
    },
)
REDUCER = ExpectedItem(
    Category.REDUCER,
    "2",
    "pza",
    {
        AttributeCode.TYPE: ("concéntrica",),
        AttributeCode.NPS: ('6"',),
        AttributeCode.NPS_2: ('4"',),
    },
)
EXPECTED = Expected(
    (FLANGE, REDUCER),
    (
        ExpectedRequirement(RequirementKind.CERTIFICATE, frozenset({0})),
        ExpectedRequirement(RequirementKind.TRANSPORT, frozenset({0, 1})),
    ),
)


@pytest.fixture
def knowledge(catalog_db: Any) -> Knowledge:
    return load_knowledge(catalog_db)


def counts(tally: Tally) -> tuple[int, int, int]:
    return tally.correct, tally.extra, tally.missed


# Métricas ---------------------------------------------------------------------------------------


def test_same_value_written_differently_counts_as_correct(knowledge: Knowledge) -> None:
    score = score_extraction(extract_with_rules(BLOCKS, knowledge), EXPECTED, knowledge)
    assert counts(score.items) == (2, 0, 0)
    assert counts(score.total()) == (12, 0, 0)
    assert counts(score.requirements) == (2, 0, 0)


def test_errors_are_counted_on_both_sides(knowledge: Knowledge) -> None:
    wrong = replace(
        FLANGE, quantity="60", attributes={**FLANGE.attributes, AttributeCode.FACE: ("RF",)}
    )
    expected = Expected((wrong,), ())
    score = score_extraction(extract_with_rules(BLOCKS, knowledge), expected, knowledge)
    assert counts(score.items) == (1, 1, 0)
    assert counts(score.fields[Category.FLANGE, "quantity"]) == (0, 1, 1)
    assert counts(score.fields[Category.FLANGE, "face"]) == (0, 0, 1)
    assert counts(score.requirements) == (0, 2, 0)


def test_missing_item_loses_all_its_fields(knowledge: Knowledge) -> None:
    empty = ExtractionPayload.model_validate_json(EMPTY)
    score = score_extraction(empty, EXPECTED, knowledge)
    assert counts(score.items) == (0, 0, 2)
    assert counts(score.critical(knowledge)) == (0, 0, 12)


def test_items_are_paired_by_content_not_by_order(knowledge: Knowledge) -> None:
    swapped = replace(EXPECTED, items=(REDUCER, FLANGE), requirements=())
    payload = extract_with_rules({k: BLOCKS[k] for k in ("B2", "B3")}, knowledge)
    assert counts(score_extraction(payload, swapped, knowledge).total()) == (12, 0, 0)


def test_interval_never_claims_certainty() -> None:
    assert interval(0, 0) is None
    low, high = interval(200, 200) or (0, 0)
    assert low == pytest.approx(0.9812, abs=1e-4)
    assert high == pytest.approx(1)


# Casos ------------------------------------------------------------------------------------------


def test_tuning_cases_are_up_to_date(root: Path) -> None:
    directory = root / "evaluation/gold/tuning"
    stored = {path.name: path.read_text(encoding="utf-8") for path in directory.glob("*.json")}
    assert render_cases() == stored


def test_every_annotated_value_is_written_in_its_case(knowledge: Knowledge) -> None:
    """Una anotación que no está en el documento mediría mal a cualquier extractor."""
    cases = load_cases(GOLD / "tuning")
    assert len(cases) == 35
    for case in cases:
        text = "\n".join(block.text for block in case.blocks)
        for item in case.expected.items:
            values = [raw for raws in item.attributes.values() for raw in raws]
            for value in [*values, *filter(None, (item.quantity, item.uom))]:
                assert value in text, (case.case_id, value)


def test_holdout_case_is_read_next_to_its_document(tmp_path: Path, root: Path) -> None:
    (tmp_path / "c01.eml").write_bytes((root / "data/demo/cases/s01.eml").read_bytes())
    item = {"category": "PIPE", "quantity": "60", "uom": "m", "attributes": {"nps": '4"'}}
    requirement = {"kind": "TRANSPORT", "items": "ALL"}
    annotation = {"items": [item], "requirements": [requirement]}
    (tmp_path / "c01.json").write_text(json.dumps(annotation), encoding="utf-8")
    [case] = load_cases(tmp_path)
    assert [block.block_id for block in case.blocks][-1] == "R1-D2-S1-R04"
    assert case.expected.requirements[0].items == frozenset({0})


@pytest.mark.parametrize(
    "annotation",
    [
        {"items": []},
        {"items": [{"category": "TUBO"}], "requirements": []},
        {"items": [], "requirements": [{"kind": "TRANSPORT", "items": [3]}]},
    ],
)
def test_bad_annotation_names_the_file(tmp_path: Path, annotation: dict[str, Any]) -> None:
    (tmp_path / "c01.txt").write_text("6 bridas", encoding="utf-8")
    (tmp_path / "c01.json").write_text(json.dumps(annotation), encoding="utf-8")
    with pytest.raises(GoldError, match=r"c01\.json"):
        load_cases(tmp_path)


# Ejecución --------------------------------------------------------------------------------------


class CountingModel:
    mode = LlmMode.LIVE

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, request: ExtractionInput, model: str) -> ModelReply:
        self.calls += 1
        return ModelReply(model, EMPTY, Usage(1000, 0, 0, 1000, 0), latency_ms=10)


def cached(model: CountingModel, directory: Path, budget_e6: int) -> evaluate.CachedModel:
    return evaluate.CachedModel(model, SETTINGS, "gpt-6-luna", budget_e6, directory)


def test_evaluation_does_not_pay_twice(tmp_path: Path) -> None:
    model, request = CountingModel(), build_input([])
    first = cached(model, tmp_path, 1_000_000)
    assert first.ask(request) == first.ask(request)
    assert cached(model, tmp_path, 0).ask(request).usage == Usage(1000, 0, 0, 1000, 0)
    assert (model.calls, first.paid_e6) == (1, 600)


def test_evaluation_stops_at_its_budget(tmp_path: Path) -> None:
    model = CountingModel()
    with pytest.raises(ModelUnavailableError, match="límite de gasto"):
        cached(model, tmp_path, 100).ask(build_input([]))
    assert model.calls == 0


def test_rules_report_runs_without_network_or_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PIPEQUOTE_OPENAI_API_KEY", raising=False)
    assert evaluate.main(["--output", str(tmp_path)]) == 0
    [path] = tmp_path.glob("*.md")
    text = path.read_text(encoding="utf-8")
    assert "Casos: 35" in text
    assert "No predicen el rendimiento" in text


def test_model_report_includes_cost(catalog_db: Any, knowledge: Knowledge, tmp_path: Path) -> None:
    cases = load_cases(GOLD / "tuning")[:2]
    results = evaluate.run_model(cases, cached(CountingModel(), tmp_path, 1_000_000).ask)
    report = evaluate.build_report("gpt-6-luna", "tuning", "low", results, catalog_db, knowledge)
    text = evaluate.render_report(report, knowledge, SETTINGS, datetime(2026, 12, 19, tzinfo=UTC))
    assert "USD 0.0012 en total" in text
    assert "0.000 (0/" in text


def test_a_wrong_reading_counts_as_a_false_exact(catalog_db: Any, knowledge: Knowledge) -> None:
    """Leer Class 300 donde dice Class 150 lleva a un producto exacto, pero equivocado."""
    text = 'Descripción: Brida WN 4" CL{} RF SCH 40 ASTM A105 ASME B16.5 | Cant.: 6 | Und.: und'
    right, wrong = ({"B1": text.format(pressure)} for pressure in (150, 300))
    read = extract_with_rules(wrong, knowledge)
    item = extract_with_rules(right, knowledge).items[0]
    expected = ExpectedItem(
        Category.FLANGE, "6", "und", {a.code: (a.value_raw,) for a in item.attributes}
    )
    impact = evaluate.Impact()
    evaluate.add_impact(impact, read, Expected((expected,), ()), catalog_db, knowledge)
    assert (impact.items, impact.with_exact) == (1, 1)
    assert (impact.false_exact, impact.lost_exact) == (1, 1)
