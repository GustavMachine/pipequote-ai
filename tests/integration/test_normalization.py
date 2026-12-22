"""Normalización con el vocabulario real de `data/reference`."""

import sqlite3
from dataclasses import replace
from typing import Any

import pytest

from pipequote.contracts import ExtractionResult, NormalizedRequest
from pipequote.contracts.enums import AttributeCode, LineType, SourceType, Verification
from pipequote.contracts.matching import NormalizedAttribute
from pipequote.domain.knowledge import Knowledge, SizeDesignation
from pipequote.domain.normalization import normalize_request
from pipequote.infrastructure.db.knowledge import load_knowledge


@pytest.fixture
def knowledge(catalog_db: sqlite3.Connection) -> Knowledge:
    return load_knowledge(catalog_db)


def evidence(block: str = "B1") -> dict[str, str]:
    return {"block_id": block, "quote": "texto"}


def item(
    ref: str, category: str | None, *attributes: tuple[str, str], **extra: Any
) -> dict[str, Any]:
    return {
        "item_ref": ref,
        "category": category,
        "description_raw": "Partida",
        "quantity_raw": None,
        "uom_raw": None,
        "attributes": [
            {"code": code, "value_raw": value, "evidence": evidence()} for code, value in attributes
        ],
        **extra,
    }


def requirement(
    nature: str, kind: str, value: str, scope: str = "ALL", **lists: list[str]
) -> dict[str, Any]:
    return {
        "requirement_ref": f"Q-{value}",
        "nature": nature,
        "kind": kind,
        "value_raw": value,
        "scope": {"type": scope, "categories": [], "item_refs": [], **lists},
        "evidence": evidence("B-correo"),
    }


def normalize(
    knowledge: Knowledge, items: list[dict[str, Any]], *requirements: dict[str, Any]
) -> NormalizedRequest:
    extraction = ExtractionResult.model_validate(
        {
            "request_id": 1,
            "items": items,
            "requirements": list(requirements),
            "unparsed_fragments": [],
        },
        strict=False,
    )
    return normalize_request(extraction, knowledge)


def attribute(result: NormalizedRequest, code: str, line: int = 0) -> NormalizedAttribute | None:
    found = [a for a in result.lines[line].attributes if a.code == code]
    return found[0] if found else None


def summary(found: NormalizedAttribute | None) -> tuple[str | None, str, str]:
    assert found is not None
    return found.norm_value, found.verification.value, found.source_type.value


# Escritura --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "raw", "expected"),
    [
        ("class", "CL150", "CLASS:150"),
        ("class", "  Clase   150 ", "CLASS:150"),
        ("schedule", "SCH 40", "SCH:40"),
        ("schedule", "Sch 40S", "SCHS:40"),
        ("schedule", "STD", "WALL:STD"),
        ("material", "ASTM A106 Gr. B", "ASTM:A106-B"),
        ("manufacture", "Sin Costura", "SEAMLESS"),
    ],
)
def test_spelling_variants(knowledge: Knowledge, code: str, raw: str, expected: str) -> None:
    result = normalize(knowledge, [item("I1", "PIPE", (code, raw))])
    assert summary(attribute(result, code)) == (expected, "VERIFIED", "CUSTOMER_DOC")


def test_every_alias_is_usable(knowledge: Knowledge) -> None:
    for (code, alias), canonical in knowledge.aliases.items():
        result = normalize(knowledge, [item("I1", "VALVE", (code, alias.upper()))])
        assert summary(attribute(result, code))[0] == canonical, alias


@pytest.mark.parametrize(
    ("code", "raw"), [("type", "check"), ("material", "A106"), ("material", "acero inoxidable")]
)
def test_unknown_term_stays_pending(knowledge: Knowledge, code: str, raw: str) -> None:
    """No se toma el valor más parecido: se conserva el texto y queda pendiente."""
    found = attribute(normalize(knowledge, [item("I1", "VALVE", (code, raw))]), code)
    assert found is not None
    assert (found.raw_value, found.norm_value) == (raw, None)
    assert found.verification is Verification.PENDING


# DN y NPS ---------------------------------------------------------------------------------------


def approved_sizes(knowledge: Knowledge) -> Knowledge:
    return replace(
        knowledge,
        sizes_by_dn={
            dn: SizeDesignation(size.nps, is_approved=True)
            for dn, size in knowledge.sizes_by_dn.items()
        },
    )


@pytest.mark.parametrize(
    ("standard", "approved", "expected"),
    [
        ("B16.5", False, ("NPS:4", "INFERRED")),  # tabla sin contrastar
        ("B16.5", True, ("NPS:4", "VERIFIED")),
        (None, True, ("NPS:4", "INFERRED")),
        ("EN 1092-1", True, ("DN:100", "VERIFIED")),
        ("DIN 2633", True, ("DN:100", "VERIFIED")),  # norma no reconocida: tampoco se convierte
    ],
)
def test_metric_size_depends_on_the_standard(
    knowledge: Knowledge, standard: str | None, approved: bool, expected: tuple[str, str]
) -> None:
    known = approved_sizes(knowledge) if approved else knowledge
    attributes = [("nps", "DN 100")] + ([("dim_std", standard)] if standard else [])
    result = normalize(known, [item("I1", "FLANGE", *attributes)])
    assert summary(attribute(result, "nps"))[:2] == expected


def test_standard_from_the_email_also_decides(knowledge: Knowledge) -> None:
    result = normalize(
        knowledge,
        [item("I1", "FLANGE", ("nps", "DN 100"))],
        requirement("CONSTRAINT", "STANDARD", "EN 1092-1"),
    )
    assert summary(attribute(result, "nps"))[0] == "DN:100"


def test_size_without_unit_is_inferred(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "PIPE", ("nps", "4"))])
    assert summary(attribute(result, "nps"))[:2] == ("NPS:4", "INFERRED")


# Datos expresados de otra forma -----------------------------------------------------------------


def test_equal_tee_has_equal_branch(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "TEE", ("type", "recta"), ("nps", '4"'))])
    assert summary(attribute(result, "nps_2")) == ("NPS:4", "VERIFIED", SourceType.RULE)


def test_reducing_tee_needs_its_branch(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "TEE", ("type", "reductora"), ("nps", '4"'))])
    assert attribute(result, "nps_2") is None
    assert AttributeCode.NPS_2 in {missing.attribute_code for missing in result.missing}


def test_valve_with_flange_face_is_flanged(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "VALVE", ("face", "RF"))])
    assert summary(attribute(result, "ends")) == ("FLG", "VERIFIED", SourceType.RULE)


def test_ends_from_a_standard_are_only_inferred(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "ELBOW", ("dim_std", "B16.9"))])
    assert summary(attribute(result, "ends")) == ("BW", "INFERRED", SourceType.RULE)


def test_deduction_never_overrides_the_customer(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "VALVE", ("face", "RF"), ("ends", "BW"))])
    assert summary(attribute(result, "ends"))[0] == "BW"
    unreadable = normalize(knowledge, [item("I1", "VALVE", ("face", "RF"), ("ends", "raros"))])
    assert summary(attribute(unreadable, "ends"))[0] is None


# Requisitos generales ---------------------------------------------------------------------------


def test_requirement_reaches_only_its_scope(knowledge: Knowledge) -> None:
    result = normalize(
        knowledge,
        [item("I1", "VALVE"), item("I2", "FLANGE")],
        requirement("CONSTRAINT", "CERTIFICATE", "EN 10204 3.1", "CATEGORY", categories=["FLANGE"]),
    )
    assert attribute(result, "certificate", line=0) is None
    found = attribute(result, "certificate", line=1)
    assert found is not None
    assert (found.norm_value, found.block_id) == ("EN10204:3.1", "B-correo")
    assert result.requirements[0].line_ids == [2]


@pytest.mark.parametrize(
    ("kind", "value"), [("OTHER", "NACE MR0175"), ("CERTIFICATE", "certificado especial")]
)
def test_unrepresented_requirement_is_kept_without_attribute(
    knowledge: Knowledge, kind: str, value: str
) -> None:
    result = normalize(knowledge, [item("I1", "VALVE")], requirement("CONSTRAINT", kind, value))
    assert result.requirements[0].attribute_code is None
    assert result.requirements[0].line_ids == [1]


def test_services_become_lines_without_quantity(knowledge: Knowledge) -> None:
    result = normalize(
        knowledge,
        [item("I1", "PIPE")],
        requirement("SERVICE", "TRANSPORT", "transporte a obra"),
        requirement("COMMERCIAL", "DISCOUNT_REQUEST", "15 % de descuento"),
    )
    assert [line.line_type for line in result.lines] == [LineType.PRODUCT, LineType.SERVICE]
    assert result.lines[1].source_ref == "Q-transporte a obra"
    assert result.lines[1].quantity_e3 is None


# Contradicciones --------------------------------------------------------------------------------


def test_contradiction_keeps_both_sources(knowledge: Knowledge) -> None:
    """Escenario S04: no hay prioridad automática entre correo y adjunto."""
    result = normalize(
        knowledge,
        [item("I1", "FLANGE", ("dim_std", "B16.5"))],
        requirement("CONSTRAINT", "STANDARD", "EN 1092-1"),
    )
    assert summary(attribute(result, "dim_std"))[:2] == (None, "PENDING")
    [conflict] = result.conflicts
    assert {(value.norm_value, value.block_id) for value in conflict.values} == {
        ("ASME:B16.5", "B1"),
        ("EN:1092-1", "B-correo"),
    }
    assert AttributeCode.DIM_STD not in {missing.attribute_code for missing in result.missing}


def test_same_value_written_twice_is_not_a_conflict(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "FLANGE", ("class", "CL150"), ("class", "150#"))])
    assert result.conflicts == []
    assert summary(attribute(result, "class"))[0] == "CLASS:150"


def test_unreadable_mention_prevents_certainty(knowledge: Knowledge) -> None:
    result = normalize(knowledge, [item("I1", "FLANGE", ("class", "CL150"), ("class", "CL15O"))])
    found = attribute(result, "class")
    assert found is not None
    assert (found.norm_value, found.raw_value) == (None, "CL15O")


# Faltantes --------------------------------------------------------------------------------------


def test_missing_lists_only_applicable_critical_attributes(knowledge: Knowledge) -> None:
    given = [("type", "SO"), ("nps", '4"'), ("class", "150#"), ("face", "RF"), ("material", "A105")]
    slip_on = normalize(knowledge, [item("I1", "FLANGE", *given)])
    assert [missing.attribute_code for missing in slip_on.missing] == ["dim_std"]
    weld_neck = normalize(knowledge, [item("I1", "FLANGE", ("type", "WN"), *given[1:])])
    assert {missing.attribute_code for missing in weld_neck.missing} == {"schedule", "dim_std"}


def test_quantity_keeps_what_was_written(knowledge: Knowledge) -> None:
    quantity = {"quantity_raw": {"value": "1.200", "evidence": evidence()}}
    line = normalize(knowledge, [item("I1", "PIPE", **quantity)]).lines[0]
    assert (line.quantity_raw, line.quantity_e3) == ("1.200", None)


def test_only_approved_equivalences_are_loaded(catalog_db: sqlite3.Connection) -> None:
    for status, reviewer in (("PROPOSED", None), ("APPROVED", 2), ("RETIRED", 2)):
        catalog_db.execute(
            """
            INSERT INTO norm_equivalence
                (attribute_code, requested_value, offered_value, relation, conditions_json,
                 source_reference, status, reviewed_by, reviewed_at)
            VALUES ('schedule', 'WALL:STD', 'SCH:40', 'EQUIVALENT', '{"nps": ["NPS:4"]}',
                    'prueba', ?, ?, ?)
            """,
            (status, reviewer, "2026-12-19T00:00:00Z" if reviewer else None),
        )
    [loaded] = load_knowledge(catalog_db).equivalences
    assert loaded.equivalence_id == 2
    assert loaded.conditions == {"nps": frozenset({"NPS:4"})}
