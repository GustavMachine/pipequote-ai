"""Escenarios de docs/10 desde la extracción hasta el dictamen, sobre el catálogo ficticio."""

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from pipequote.contracts import CompatibilityReport, ExtractionResult, NormalizedRequest
from pipequote.contracts.enums import AttributeCode, Currency, LineType, Verdict
from pipequote.domain.compatibility import evaluate
from pipequote.domain.normalization import normalize_request
from pipequote.infrastructure.db.catalog import find_candidates
from pipequote.infrastructure.db.knowledge import load_knowledge


def run(
    db: sqlite3.Connection, extraction: ExtractionResult
) -> tuple[NormalizedRequest, dict[int, CompatibilityReport]]:
    knowledge = load_knowledge(db)
    request = normalize_request(extraction, knowledge)
    reports = {}
    for line in request.lines:
        if line.line_type is LineType.SERVICE:
            continue
        assert line.category_code is not None
        size = next(a.norm_value for a in line.attributes if a.code is AttributeCode.NPS)
        assert size is not None
        found = find_candidates(
            db,
            line_id=line.line_id,
            category=line.category_code,
            size=size,
            on_date=date(2026, 12, 18),
            currency=Currency.USD,
        )
        reports[line.line_id] = evaluate(line, found, knowledge, request.requirements)
    return request, reports


def load_case(root: Path, name: str) -> dict[str, Any]:
    text = (root / f"data/demo/cases/{name}.json").read_text(encoding="utf-8")
    return dict(json.loads(text)["extraction"])


def sku(db: sqlite3.Connection, product_id: int) -> str:
    query = "SELECT sku FROM product WHERE product_id = ?"
    return str(db.execute(query, (product_id,)).fetchone()[0])


def best_sku(db: sqlite3.Connection, report: CompatibilityReport) -> str:
    return sku(db, report.results[0].product_id)


def test_s01_mixed_request(catalog_db: sqlite3.Connection, root: Path) -> None:
    case = ExtractionResult.model_validate_json(json.dumps(load_case(root, "s01")))
    request, reports = run(catalog_db, case)

    valve, flange, pipe = reports[1], reports[2], reports[3]
    assert valve.results[0].verdict is Verdict.INSUFFICIENT_DATA
    assert [missing.attribute_code for missing in request.missing] == ["trim"]
    assert best_sku(catalog_db, valve) == "DEMO-VALVE-GATE-4-150-A216WCB"

    assert flange.results[0].verdict is Verdict.EXACT
    assert flange.exceptions == []
    assert best_sku(catalog_db, flange) == "DEMO-FLANGE-WN-4-150-RF-S40-A105"

    # Sin una equivalencia aprobada, STD empata con todos los schedules: decide el técnico.
    tied = {
        sku(catalog_db, result.product_id)
        for result in pipe.results
        if result.verdict is Verdict.REVIEW_REQUIRED
    }
    assert tied == {f"DEMO-PIPE-4-S{number}-A106B" for number in (40, 80, 160)}

    quantities = [(line.quantity_e3, line.uom) for line in request.lines[:3]]
    assert quantities == [(6000, "EA"), (12000, "EA"), (60000, "M")]
    assert [line.description_raw for line in request.lines[3:]] == [
        "pintura epóxica",
        "transporte a obra",
    ]


def test_s03_metric_flange_never_gets_accepted(catalog_db: sqlite3.Connection, root: Path) -> None:
    case = load_case(root, "s01")
    flange = case["items"][1]
    changes = {"nps": "DN 100", "class": "PN 16", "dim_std": "EN 1092-1"}
    for attribute in flange["attributes"]:
        attribute["value_raw"] = changes.get(attribute["code"], attribute["value_raw"])
    _, reports = run(catalog_db, ExtractionResult.model_validate_json(json.dumps(case)))
    verdicts = {result.verdict for result in reports[2].results}
    assert reports[2].results, "la búsqueda amplia debe mostrar las NPS 4"
    assert Verdict.EXACT not in verdicts
    assert reports[2].results[0].verdict is Verdict.REVIEW_REQUIRED
