import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError

from pipequote.contracts import CONTRACTS, ExtractionPayload
from pipequote.contracts.export import main

Examples = dict[str, dict[str, Any]]


def validate(example: dict[str, Any]) -> Any:
    return CONTRACTS[example["contract"]].model_validate_json(json.dumps(example))


def edited(example: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    """Copia del ejemplo con un valor cambiado; `path` usa puntos: `lines.0.note`."""
    result = copy.deepcopy(example)
    *parents, last = [int(key) if key.isdigit() else key for key in path.split(".")]
    target: Any = result
    for key in parents:
        target = target[key]
    target[last] = value
    return result


def test_every_contract_has_a_documented_example(documented_examples: Examples) -> None:
    assert documented_examples.keys() == CONTRACTS.keys()


@pytest.mark.parametrize("name", CONTRACTS)
def test_documented_example_is_valid_and_round_trips(
    name: str, documented_examples: Examples
) -> None:
    example = documented_examples[name]
    assert validate(example).model_dump(mode="json") == example


@pytest.mark.parametrize("name", CONTRACTS)
def test_unknown_field_is_rejected(name: str, documented_examples: Examples) -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        validate({**documented_examples[name], "campo_extra": 1})


@pytest.mark.parametrize(
    ("contract", "path", "value", "message"),
    [
        # Ausente es null, nunca vacío; y los importes no admiten decimales ni texto.
        ("IngestedRequest", "subject", "", "at least 1 character"),
        ("IngestedRequest", "received_at", "2026-12-18T14:05:00", "timezone"),
        ("PricedQuote", "total_minor", 289417.0, "valid integer"),
        ("PricedQuote", "total_minor", "289417", "valid integer"),
        # Evidencia y procedencia.
        ("DocumentBlocks", "blocks.1.block_id", "R1-D1-P1-B01", "block_id repetido"),
        ("DocumentBlocks", "blocks.0.location.page_no", None, "página o su fila"),
        ("ExtractionResult", "items.0.attributes.0.evidence", None, "should be an object"),
        ("ExtractionResult", "requirements.0.scope.categories", [], "CATEGORY"),
        ("NormalizedRequest", "lines.0.attributes.0.block_id", None, "exige su cita"),
        ("NormalizedRequest", "lines.0.attributes.0.norm_value", None, "PENDING"),
        ("CandidateSet", "candidates.0.price.unit_price_e4", None, "moneda y precio"),
        ("CandidateSet", "candidates.0.price.unit_price_e4", 0, "greater than 0"),
        ("CandidateSet", "candidates.0.stock.as_of", None, "cantidad y fecha"),
        # Compatibilidad: un dictamen no puede afirmar más que sus comprobaciones.
        ("CompatibilityReport", "results.0.verdict", "EXACT", "EXACT exige MATCH"),
        ("CompatibilityReport", "results.0.checks.1.result", "MATCH", "idénticos"),
        ("CompatibilityReport", "results.0.checks.1.result", "EQUIVALENT", "equivalencia"),
        ("CompatibilityReport", "results.0.checks.1.offered", None, "UNKNOWN"),
        # Decisiones humanas.
        ("ReviewDecision", "justification", "   ", "pattern"),
        ("ReviewDecision", "decided_by", None, "valid integer"),
        ("ReviewDecision", "candidate_id", None, "requiere `candidate_id`"),
        ("ReviewDecision", "unit_price_e4", 100, "no admite `unit_price_e4`"),
        # Cotización.
        ("PricedQuote", "lines.0.note", None, "explicar el motivo"),
        ("PricedQuote", "lines.0.net_minor", 100, "no lleva importes"),
        ("PricedQuote", "lines.1.net_minor", 46199, "neto distinto"),
        ("PricedQuote", "lines.1.uom", None, "exige cantidad"),
        ("PricedQuote", "lines.1.unit_price_e4", None, "exige cantidad"),
        ("PricedQuote", "subtotal_minor", 250276, "subtotal"),
        ("PricedQuote", "total_minor", 289418, "total distinto"),
        ("PricedQuote", "tax.ipm_minor", 6133, "IGV más IPM"),
        ("AuditEvent", "user_id", None, "user_id"),
    ],
)
def test_incoherent_value_is_rejected(
    contract: str, path: str, value: Any, message: str, documented_examples: Examples
) -> None:
    with pytest.raises(ValidationError, match=message):
        validate(edited(documented_examples[contract], path, value))


def test_scope_cannot_cite_a_missing_item(documented_examples: Examples) -> None:
    scope = {"type": "ITEMS", "categories": [], "item_refs": ["I9"]}
    example = edited(documented_examples["ExtractionResult"], "requirements.0.scope", scope)
    with pytest.raises(ValidationError, match="I9"):
        validate(example)


def test_model_payload_cannot_express_commercial_power() -> None:
    """El modelo de IA no dispone de ningún campo para precios, descuentos ni aprobaciones."""
    schema = ExtractionPayload.model_json_schema()
    names = set(schema["properties"])
    for definition in schema["$defs"].values():
        names |= set(definition.get("properties", {}))
    forbidden = ("price", "discount", "approv", "total", "confidence", "verdict", "product_id")
    assert not [name for name in names if any(word in name for word in forbidden)]


def test_versioned_schemas_are_current(root: Any) -> None:
    assert main(["--check", "--dir", str(root / "schemas")]) == 0


def test_schema_check_detects_drift(tmp_path: Any) -> None:
    args = ["--dir", str(tmp_path)]
    assert main(args) == 0
    assert main([*args, "--check"]) == 0
    (tmp_path / "AuditEvent.schema.json").write_text("{}", encoding="utf-8")
    assert main([*args, "--check"]) == 1
