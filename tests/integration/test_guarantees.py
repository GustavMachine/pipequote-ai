"""Reglas que debe garantizar la base aunque falle la aplicación (docs/03, §4)."""

import sqlite3
from typing import Any

import pytest

NOW = "2026-12-18T15:00:00Z"


def insert(db: sqlite3.Connection, table: str, verb: str = "INSERT", **values: Any) -> int:
    marks = ", ".join("?" * len(values))
    cursor = db.execute(
        f"{verb} INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


QUOTE: dict[str, Any] = {
    "quote_number": "DEMO-1",
    "version": 1,
    "request_id": 1,
    "status": "DRAFT",
    "currency": "USD",
    "issue_date": "2026-12-18",
    "valid_until": "2026-12-28",
    "subtotal_minor": 10000,
    "global_discount_bp": 0,
    "global_discount_minor": 0,
    "taxable_minor": 10000,
    "tax_rate_id": 1,
    "tax_minor": 1800,
    "total_minor": 11800,
}
LINE: dict[str, Any] = {
    "quote_id": 1,
    "line_id": 1,
    "status": "QUOTED",
    "description": "Brida",
    "quantity_e3": 1000,
    "uom": "EA",
    "unit_price_e4": 1_000_000,
    "price_origin": "MANUAL",
    "gross_minor": 10000,
    "discount_bp": 0,
    "discount_minor": 0,
    "net_minor": 10000,
}
APPROVE = """
    UPDATE quote
    SET status = 'APPROVED', approved_by = 1, approved_at = '2026-12-18T15:00:00Z',
        payload_sha256 = 'x'
    WHERE quote_id = 1
"""


@pytest.fixture
def seeded(db: sqlite3.Connection) -> sqlite3.Connection:
    """Solicitud mínima con una cotización en borrador de una línea."""
    insert(db, "app_user", display_name="Demo", role="APPROVER", is_simulated=1)
    insert(
        db,
        "request",
        channel="MANUAL",
        received_at=NOW,
        content_hash="h",
        status="IN_REVIEW",
        is_synthetic=1,
    )
    for line_no in (1, 2):
        insert(
            db,
            "request_line",
            request_id=1,
            line_no=line_no,
            line_type="PRODUCT",
            description_raw="Brida",
        )
    insert(
        db,
        "tax_rate",
        igv_bp=1550,
        ipm_bp=250,
        valid_from="2026-01-01",
        valid_to="2026-12-31",
        source_reference="prueba",
    )
    insert(db, "quote", **QUOTE)
    insert(db, "quote_line", **LINE)
    return db


def test_audit_log_is_append_only(db: sqlite3.Connection) -> None:
    event = {
        "occurred_at": NOW,
        "actor_type": "SYSTEM",
        "entity": "request",
        "entity_id": "1",
        "action": "CREATED",
    }
    insert(db, "audit_event", **event)
    for statement in ("UPDATE audit_event SET action = 'X'", "DELETE FROM audit_event"):
        with pytest.raises(sqlite3.IntegrityError, match="solo admite inserciones"):
            db.execute(statement)
    with pytest.raises(sqlite3.IntegrityError, match="solo admite inserciones"):
        insert(db, "audit_event", verb="INSERT OR REPLACE", event_id=1, **event)


def test_draft_quote_can_change(seeded: sqlite3.Connection) -> None:
    seeded.execute("UPDATE quote SET valid_until = '2026-12-30'")
    seeded.execute("UPDATE quote_line SET description = 'Otra'")
    seeded.execute("DELETE FROM quote_line")


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE quote SET valid_until = '2027-12-31'",
        "UPDATE quote SET status = 'DRAFT'",
        "UPDATE quote SET status = 'SUPERSEDED', payload_sha256 = 'y'",
        "DELETE FROM quote",
        "UPDATE quote_line SET description = 'Otra'",
        "UPDATE quote_line SET quote_id = 2",
        "DELETE FROM quote_line",
    ],
)
def test_approved_quote_is_frozen(seeded: sqlite3.Connection, statement: str) -> None:
    insert(seeded, "quote", **{**QUOTE, "version": 2})
    seeded.execute(APPROVE)
    with pytest.raises(sqlite3.IntegrityError, match="una cotización aprobada"):
        seeded.execute(statement + " WHERE quote_id = 1")


def test_approved_quote_rejects_new_and_replaced_lines(seeded: sqlite3.Connection) -> None:
    seeded.execute(APPROVE)
    with pytest.raises(sqlite3.IntegrityError, match="una cotización aprobada"):
        insert(seeded, "quote_line", **{**LINE, "line_id": 2})
    with pytest.raises(sqlite3.IntegrityError, match="una cotización aprobada"):
        insert(seeded, "quote", verb="INSERT OR REPLACE", quote_id=1, **QUOTE)


def test_approved_quote_can_only_be_superseded(seeded: sqlite3.Connection) -> None:
    seeded.execute(APPROVE)
    seeded.execute("UPDATE quote SET status = 'SUPERSEDED' WHERE quote_id = 1")
    with pytest.raises(sqlite3.IntegrityError, match="una cotización aprobada"):
        seeded.execute("UPDATE quote SET status = 'APPROVED' WHERE quote_id = 1")


def test_only_one_approved_version_per_request(seeded: sqlite3.Connection) -> None:
    seeded.execute(APPROVE)
    insert(seeded, "quote", **{**QUOTE, "version": 2})
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        seeded.execute(APPROVE.replace("quote_id = 1", "quote_id = 2"))


def test_approval_requires_author_and_fingerprint(seeded: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        seeded.execute("UPDATE quote SET status = 'APPROVED'")


def attribute(db: sqlite3.Connection) -> None:
    insert(
        db,
        "attribute_def",
        attribute_code="schedule",
        name_es="Schedule",
        data_type="ENUM",
        description="Espesor",
    )


def test_approved_equivalence_requires_reviewer(seeded: sqlite3.Connection) -> None:
    attribute(seeded)
    record = {
        "attribute_code": "schedule",
        "requested_value": "A",
        "offered_value": "B",
        "relation": "EQUIVALENT",
        "source_reference": "prueba",
    }
    insert(seeded, "norm_equivalence", status="PROPOSED", **record)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(seeded, "norm_equivalence", status="APPROVED", **record)
    insert(seeded, "norm_equivalence", status="APPROVED", reviewed_by=1, reviewed_at=NOW, **record)


@pytest.mark.parametrize(
    "owner",
    [{"product_id": None, "service_id": None}, {"product_id": 1, "service_id": 1}],
)
def test_price_belongs_to_one_owner(db: sqlite3.Connection, owner: dict[str, int | None]) -> None:
    insert(db, "category", category_code="PIPE", name_es="Tubería")
    insert(
        db,
        "product",
        sku="DEMO",
        category_code="PIPE",
        description="Tubo",
        uom="M",
        is_active=1,
        is_synthetic=1,
    )
    insert(db, "service", code="S", name_es="Pintura", uom="SERVICE", is_synthetic=1)
    price = {
        "currency": "USD",
        "unit_price_e4": 1,
        "valid_from": "2026-01-01",
        "source_label": "prueba",
    }
    insert(db, "price", product_id=1, **price)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(db, "price", **owner, **price)


def test_recorded_call_cannot_claim_cost(seeded: sqlite3.Connection) -> None:
    call = {
        "request_id": 1,
        "mode": "RECORDED",
        "model": "m",
        "prompt_version": "1",
        "schema_version": "1.0",
        "input_hash": "h",
        "outcome": "OK",
    }
    insert(seeded, "llm_call", **call)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(seeded, "llm_call", cost_usd_e6=100, **call)


def test_correction_keeps_original_value(seeded: sqlite3.Connection) -> None:
    """Solo puede haber un valor vigente; corregir exige marcar el anterior, no borrarlo."""
    attribute(seeded)
    value = {
        "line_id": 1,
        "attribute_code": "schedule",
        "norm_value": "SCH:40",
        "source_type": "USER",
        "verification": "VERIFIED",
    }
    insert(seeded, "line_attribute", **value)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        insert(seeded, "line_attribute", **value)


def test_closing_an_exception_requires_a_reason(seeded: sqlite3.Connection) -> None:
    insert(
        seeded,
        "exception_case",
        request_id=1,
        code="NO_PRICE",
        is_blocking=1,
        owner_role="SALES",
        detail_json="{}",
        status="OPEN",
        opened_at=NOW,
    )
    close = "UPDATE exception_case SET status = 'RESOLVED', resolved_at = ?, resolved_by = 1"
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        seeded.execute(close, (NOW,))
    seeded.execute(close + ", resolution_note = 'Precio manual'", (NOW,))
