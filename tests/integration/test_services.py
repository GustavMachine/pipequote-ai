"""De la extracción a la cotización aprobada, con el catálogo de demostración."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pipequote.contracts import DocumentBlocks, ExtractionResult, IngestedRequest, ReviewDecision
from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    Currency,
    DecisionType,
    QuoteLineStatus,
    QuoteStatus,
    RequestStatus,
    Uom,
)
from pipequote.infrastructure.db import quote_store, request_store
from pipequote.services.common import Actor, NotAllowedError, QuoteTerms, ServiceError
from pipequote.services.demo import TERMS, decide_s01, quote_s01
from pipequote.services.intake import register_request
from pipequote.services.quotes import approve_quote, prepare_quote, reject_quote
from pipequote.services.review import (
    correct_attribute,
    correct_category,
    correct_quantity,
    process_extraction,
    record_decision,
    reevaluate_line,
    reopen_line,
    resolve_requirement,
    set_global_discount,
)

type Case = dict[str, Any]
type Edit = Callable[[dict[str, Any]], None]

NOW = datetime(2026, 12, 18, 16, tzinfo=UTC)
SALES, TECHNICAL, APPROVER = (Actor(user_id, NOW) for user_id in (1, 2, 3))
PIPE = "DEMO-PIPE-4-S40-A106B"


class Desk:
    """Mesa de trabajo sobre una solicitud: S01 con los cambios que pida cada prueba."""

    def __init__(
        self, db: sqlite3.Connection, case: Case, edit: Edit | None = None, customer: int | None = 1
    ) -> None:
        self.db = db
        if edit:
            edit(case["extraction"])
        request = IngestedRequest.model_validate_json(json.dumps(case["request"]))
        blocks = DocumentBlocks.model_validate_json(json.dumps(case["blocks"]))
        extraction = ExtractionResult.model_validate_json(json.dumps(case["extraction"]))
        register_request(
            db, request, blocks, storage_paths={1: "a", 2: "b"}, at=NOW, customer_id=customer
        )
        process_extraction(db, extraction, TERMS, at=NOW)

    def line(self, number: int) -> int:
        lines = request_store.load_lines(self.db, 1)
        return next(stored.line.line_id for stored in lines if stored.line_no == number)

    def codes(self, number: int | None = None) -> list[str]:
        """Excepciones abiertas de una línea, o de la solicitud si no se indica."""
        rows = self.db.execute(
            "SELECT code FROM exception_case WHERE status = 'OPEN' AND line_id IS ? ORDER BY 1",
            (self.line(number) if number else None,),
        )
        return [row["code"] for row in rows]

    def candidate(self, number: int, sku: str) -> int:
        row = self.db.execute(
            """
            SELECT candidate_id FROM match_candidate JOIN product USING (product_id)
            WHERE line_id = ? AND sku = ? AND is_current = 1
            """,
            (self.line(number), sku),
        ).fetchone()
        return int(row[0])

    def value(self, number: int, code: AttributeCode) -> str | None:
        line = request_store.load_lines(self.db, 1)[number - 1].line
        return next((a.norm_value for a in line.attributes if a.code is code), None)

    def decide(
        self, number: int, kind: DecisionType, actor: Actor, **values: int
    ) -> ReviewDecision:
        return record_decision(self.db, self.line(number), kind, TERMS, actor, "Motivo", **values)

    def accept_pipe(self) -> ReviewDecision:
        candidate = self.candidate(3, PIPE)
        return self.decide(3, DecisionType.ACCEPT_SUBSTITUTE, TECHNICAL, candidate_id=candidate)

    def correct(self, number: int, code: AttributeCode, value: str) -> None:
        correct_attribute(self.db, self.line(number), code, value, TERMS, SALES, "Aclarado")

    def status(self) -> str:
        return str(self.db.execute("SELECT status FROM request").fetchone()[0])

    def count(self, table: str) -> int:
        return int(self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


@pytest.fixture
def case(root: Path) -> Case:
    return dict(json.loads((root / "data/demo/cases/s01.json").read_text(encoding="utf-8")))


@pytest.fixture
def desk(catalog_db: sqlite3.Connection, case: Case) -> Desk:
    return Desk(catalog_db, case)


@pytest.fixture
def flange(catalog_db: sqlite3.Connection, case: Case) -> Desk:
    """Solicitud con una sola brida exacta, con precio y existencia."""
    return Desk(catalog_db, case, only("I2"))


def only(ref: str, edit: Callable[[dict[str, Any]], None] | None = None) -> Edit:
    """Deja una sola partida, sin requisitos, y permite modificarla."""

    def apply(extraction: dict[str, Any]) -> None:
        extraction["items"] = [item for item in extraction["items"] if item["item_ref"] == ref]
        extraction["requirements"] = []
        if edit:
            edit(extraction["items"][0])

    return apply


def with_requirement(nature: str, kind: str, value: str) -> Edit:
    def apply(extraction: dict[str, Any]) -> None:
        only("I2")(extraction)
        extraction["requirements"] = [
            {
                "requirement_ref": "Q9",
                "nature": nature,
                "kind": kind,
                "value_raw": value,
                "scope": {"type": "ALL", "categories": [], "item_refs": []},
                "evidence": {"block_id": "R1-D1-P1-B02", "quote": value},
            }
        ]

    return apply


# Recorrido S01 ----------------------------------------------------------------------------------


def test_s01_starts_with_the_expected_work(desk: Desk) -> None:
    assert desk.status() == RequestStatus.IN_REVIEW
    assert [desk.codes(number) for number in range(1, 6)] == [
        ["MISSING_ATTRIBUTE"],
        [],
        ["TECHNICAL_REVIEW"],
        ["MISSING_ATTRIBUTE", "NO_PRICE"],
        ["MISSING_ATTRIBUTE", "NO_PRICE"],
    ]


def test_s01_reaches_the_documented_total(
    catalog_db: sqlite3.Connection, tmp_path: Path, documented_examples: dict[str, dict[str, Any]]
) -> None:
    approval = quote_s01(catalog_db, tmp_path)
    assert approval.quote.status is QuoteStatus.APPROVED
    assert approval.warnings == []
    actual = approval.quote.priced.model_dump(mode="json")
    expected = json.loads(json.dumps(documented_examples["PricedQuote"]))
    for line in (*actual["lines"], *expected["lines"]):
        del line["description"]  # la documentación usa descripciones más cuidadas
    assert actual == expected
    assert catalog_db.execute("SELECT status FROM request").fetchone()[0] == RequestStatus.QUOTED


def test_every_amount_leads_to_the_source_document(
    catalog_db: sqlite3.Connection, tmp_path: Path
) -> None:
    quote = quote_s01(catalog_db, tmp_path).quote
    trace = quote_store.trace_quote(catalog_db, quote.quote_id)
    flange = {row["attribute_code"]: row for row in trace if row["line_no"] == 2}
    size, certificate = flange["nps"], flange["certificate"]
    assert (size["source_quote"], size["source_filename"]) == ('4"', "lista_materiales.xlsx")
    assert (size["source_sheet_name"], size["source_row_no"]) == ("Materiales", 3)
    assert (certificate["source_kind"], certificate["source_page_no"]) == ("EMAIL_BODY", 1)
    pipe = next(row for row in trace if row["line_no"] == 3)
    assert (pipe["sku"], pipe["decided_by"]) == (PIPE, "Demo Técnico")
    assert all(row["source_block_id"] for row in trace if row["net_minor"] is not None)


def test_approved_quote_is_rebuilt_with_the_same_fingerprint(
    catalog_db: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    quote = quote_s01(catalog_db, tmp_path).quote
    (stored,) = catalog_db.execute("SELECT payload_sha256 FROM quote").fetchone()
    assert quote_store.fingerprint(quote.priced) == stored
    catalog_db.execute("UPDATE request SET is_synthetic = 0")
    with pytest.raises(ValueError, match="no coincide con su huella"):
        quote_store.load_quote(catalog_db, quote.quote_id)


def test_every_action_is_audited(catalog_db: sqlite3.Connection, tmp_path: Path) -> None:
    quote_s01(catalog_db, tmp_path)
    events = catalog_db.execute("SELECT * FROM audit_event ORDER BY event_id").fetchall()
    assert [event["action"] for event in events] == [
        "RECEIVED",
        "EVALUATED",
        "ACCEPT_SUBSTITUTE",
        "SET_DISCOUNT",
        "CORRECT_QUANTITY",
        "SET_PRICE",
        "CORRECT_QUANTITY",
        "SET_PRICE",
        "SET_GLOBAL_DISCOUNT",
        "EXCLUDE",
        "PREPARE",
        "APPROVE",
    ]
    assert {event["actor_type"] for event in events if event["action"] != "EVALUATED"} == {"USER"}


# Roles y motivos --------------------------------------------------------------------------------


def test_sales_cannot_accept_a_substitute(desk: Desk) -> None:
    candidate = desk.candidate(3, PIPE)
    with pytest.raises(NotAllowedError, match="TECHNICAL"):
        desk.decide(3, DecisionType.ACCEPT_SUBSTITUTE, SALES, candidate_id=candidate)
    assert desk.count("line_decision") == 0


def test_incompatible_product_cannot_be_accepted(desk: Desk) -> None:
    (candidate,) = desk.db.execute(
        "SELECT min(candidate_id) FROM match_candidate WHERE line_id = ? AND verdict = ?",
        (desk.line(2), "INCOMPATIBLE"),
    ).fetchone()
    for kind in (DecisionType.ACCEPT_SUBSTITUTE, DecisionType.SELECT_PRODUCT):
        with pytest.raises(ServiceError, match="exige un dictamen"):
            desk.decide(2, kind, TECHNICAL, candidate_id=candidate)


def test_reason_is_mandatory_and_failure_changes_nothing(desk: Desk) -> None:
    with pytest.raises(ServiceError, match="motivo"):
        record_decision(desk.db, desk.line(1), DecisionType.EXCLUDE, TERMS, APPROVER, "  ")
    with pytest.raises(ServiceError, match="motivo"):
        correct_quantity(desk.db, desk.line(1), 1000, Uom.EA, TERMS, SALES, "")
    assert request_store.load_lines(desk.db, 1)[0].line.quantity_e3 == 6000


def test_decision_reports_what_it_resolved(desk: Desk) -> None:
    [resolved] = desk.accept_pipe().resolves_exceptions
    row = desk.db.execute(
        "SELECT * FROM exception_case WHERE exception_id = ?", (resolved,)
    ).fetchone()
    assert (row["code"], row["status"], row["resolved_by"]) == ("TECHNICAL_REVIEW", "RESOLVED", 2)
    assert row["resolution_note"] == "Motivo"


# Correcciones -----------------------------------------------------------------------------------


def test_correcting_an_attribute_reevaluates_the_line(desk: Desk) -> None:
    desk.correct(1, AttributeCode.TRIM, "trim 8")
    (verdict,) = desk.db.execute(
        "SELECT verdict FROM match_candidate WHERE candidate_id = ?",
        (desk.candidate(1, "DEMO-VALVE-GATE-4-150-A216WCB"),),
    ).fetchone()
    assert verdict == "EXACT"
    assert "MISSING_ATTRIBUTE" not in desk.codes(1)


def test_correction_keeps_the_original_and_voids_decisions(desk: Desk) -> None:
    desk.accept_pipe()
    desk.correct(3, AttributeCode.SCHEDULE, "SCH 80")
    rows = desk.db.execute(
        """
        SELECT norm_value, source_type, superseded_by IS NULL FROM line_attribute
        WHERE line_id = ? AND attribute_code = 'schedule' ORDER BY line_attribute_id
        """,
        (desk.line(3),),
    ).fetchall()
    assert [tuple(row) for row in rows] == [("WALL:STD", "CUSTOMER_DOC", 0), ("SCH:80", "USER", 1)]
    assert "TECHNICAL_REVIEW" not in desk.codes(3)
    assert desk.db.execute("SELECT voided_at FROM line_decision").fetchone()[0] is not None


def test_unknown_value_is_rejected(desk: Desk) -> None:
    with pytest.raises(ServiceError, match="no es un valor reconocido"):
        desk.correct(1, AttributeCode.TRIM, "el normal")


def test_changing_the_standard_rereads_the_metric_size(
    catalog_db: sqlite3.Connection, case: Case
) -> None:
    def metric(item: dict[str, Any]) -> None:
        next(a for a in item["attributes"] if a["code"] == "nps")["value_raw"] = "DN 100"

    desk = Desk(catalog_db, case, only("I2", metric))
    assert desk.codes(1) == ["TECHNICAL_REVIEW"]  # se leyó como NPS 4, pero sin confirmar
    assert desk.value(1, AttributeCode.NPS) == "NPS:4"
    desk.correct(1, AttributeCode.DIM_STD, "EN 1092-1")
    assert desk.value(1, AttributeCode.NPS) == "DN:100"


def test_typing_a_dn_does_not_sign_its_conversion(flange: Desk) -> None:
    flange.correct(1, AttributeCode.NPS, "DN 100")
    assert flange.value(1, AttributeCode.NPS) == "DN:100"
    assert flange.codes(1) == ["TECHNICAL_REVIEW"]


def test_deduced_value_follows_its_source(catalog_db: sqlite3.Connection, case: Case) -> None:
    def tee(item: dict[str, Any]) -> None:
        item["category"] = "TEE"
        item["attributes"] = [a for a in item["attributes"] if a["code"] in {"type", "nps"}]
        next(a for a in item["attributes"] if a["code"] == "type")["value_raw"] = "recta"

    desk = Desk(catalog_db, case, only("I2", tee))
    assert desk.value(1, AttributeCode.NPS_2) == "NPS:4"
    desk.correct(1, AttributeCode.NPS, '6"')
    assert desk.value(1, AttributeCode.NPS_2) == "NPS:6"
    desk.correct(1, AttributeCode.TYPE, "reductora")
    assert desk.value(1, AttributeCode.NPS_2) is None


def test_missing_family_can_be_corrected(catalog_db: sqlite3.Connection, case: Case) -> None:
    desk = Desk(catalog_db, case, only("I2", lambda item: item.update(category=None)))
    assert desk.codes(1) == ["MISSING_ATTRIBUTE"]
    correct_category(desk.db, desk.line(1), Category.FLANGE, TERMS, SALES, "Es una brida")
    assert desk.codes(1) == []


def test_conflict_waits_for_a_person(catalog_db: sqlite3.Connection, case: Case) -> None:
    """Escenario S04."""

    def contradict(item: dict[str, Any]) -> None:
        source = {"block_id": "R1-D1-P1-B02", "quote": "Class 300"}
        other = {"code": "class", "value_raw": "Class 300", "evidence": source}
        item["attributes"].append(other)

    desk = Desk(catalog_db, case, only("I2", contradict))
    assert desk.codes(1) == ["SOURCE_CONFLICT"]
    detail = json.loads(desk.db.execute("SELECT detail_json FROM exception_case").fetchone()[0])
    values = {value["norm_value"] for value in detail["conflicts"][0]["values"]}
    assert values == {"CLASS:150", "CLASS:300"}

    # Excluir y reincorporar la línea no hace olvidar la contradicción.
    desk.decide(1, DecisionType.EXCLUDE, APPROVER)
    assert desk.codes(1) == []
    reopen_line(desk.db, desk.line(1), TERMS, APPROVER, "El cliente insiste")
    assert desk.codes(1) == ["SOURCE_CONFLICT"]
    desk.correct(1, AttributeCode.CLASS, "CL150")
    assert desk.codes(1) == []


# Precios, unidades y descuentos -----------------------------------------------------------------


def test_price_problems_block_until_a_person_sets_the_price(flange: Desk) -> None:
    """Escenario S09."""
    for change, code in (
        ("UPDATE price SET currency = 'PEN'", "CURRENCY_MISMATCH"),
        ("UPDATE price SET currency = 'USD', valid_to = '2026-12-10'", "PRICE_EXPIRED"),
        ("DELETE FROM price", "NO_PRICE"),
    ):
        flange.db.execute(change)
        flange.db.commit()
        reevaluate_line(flange.db, flange.line(1), TERMS, SALES, "Lista de precios nueva")
        assert flange.codes(1) == [code]
    flange.decide(1, DecisionType.SET_PRICE, SALES, unit_price_e4=400_000)
    assert flange.codes(1) == []


def test_pipes_by_the_piece_are_not_priced_by_the_metre(
    catalog_db: sqlite3.Connection, case: Case
) -> None:
    def pieces(item: dict[str, Any]) -> None:
        item["uom_raw"]["value"] = "und"
        next(a for a in item["attributes"] if a["code"] == "schedule")["value_raw"] = "SCH 40"

    desk = Desk(catalog_db, case, only("I3", pieces))
    assert desk.codes(1) == ["UOM_MISMATCH"]
    # Un precio manual no lo arregla: hay que saber cuántos metros son.
    desk.decide(1, DecisionType.SET_PRICE, SALES, unit_price_e4=10_000)
    assert desk.codes(1) == ["UOM_MISMATCH"]
    correct_quantity(desk.db, desk.line(1), 60_000, Uom.M, TERMS, SALES, "10 tubos de 6 m")
    assert desk.codes(1) == []
    [line] = prepare_quote(desk.db, 1, TERMS, SALES).priced.lines
    assert line.unit_price_e4 == 247_500  # el precio manual era por pieza y dejó de valer


def test_manual_price_belongs_to_the_chosen_product(desk: Desk) -> None:
    desk.accept_pipe()
    desk.decide(3, DecisionType.SET_PRICE, SALES, unit_price_e4=10_000)
    other = desk.candidate(3, "DEMO-PIPE-4-S80-A106B")
    desk.decide(3, DecisionType.ACCEPT_SUBSTITUTE, TECHNICAL, candidate_id=other)
    in_force = desk.db.execute("SELECT decision_type FROM line_decision WHERE voided_at IS NULL")
    assert [row[0] for row in in_force] == ["ACCEPT_SUBSTITUTE"]


def test_discount_over_the_limit_needs_the_approver(flange: Desk) -> None:
    flange.decide(1, DecisionType.SET_DISCOUNT, SALES, discount_bp=800)
    assert flange.codes(1) == ["DISCOUNT_OVER_LIMIT"]
    flange.decide(1, DecisionType.SET_DISCOUNT, APPROVER, discount_bp=800)
    assert flange.codes(1) == []
    # Tampoco quien aprueba puede pasar de su propio límite.
    flange.decide(1, DecisionType.SET_DISCOUNT, APPROVER, discount_bp=9000)
    assert flange.codes(1) == ["DISCOUNT_OVER_LIMIT"]


def test_global_discount_has_its_own_limit(flange: Desk) -> None:
    set_global_discount(flange.db, 1, 400, TERMS, SALES, "Pedido grande")
    assert flange.codes() == ["DISCOUNT_OVER_LIMIT"]
    assert flange.status() == RequestStatus.IN_REVIEW
    set_global_discount(flange.db, 1, 300, TERMS, SALES, "Ajustado")
    assert flange.codes() == []
    with pytest.raises(NotAllowedError):
        set_global_discount(flange.db, 1, 100, TERMS, TECHNICAL, "No le corresponde")


def test_requested_discount_is_never_applied(catalog_db: sqlite3.Connection, case: Case) -> None:
    """Escenario S10."""
    edit = with_requirement("COMMERCIAL", "DISCOUNT_REQUEST", "15 % de descuento")
    desk = Desk(catalog_db, case, edit)
    quote = prepare_quote(desk.db, 1, TERMS, SALES)
    assert quote.status is QuoteStatus.PENDING_APPROVAL
    assert quote.priced.total_minor == 46_200 + 8_316
    assert desk.count("requirement") == 1


# Requisitos que el catálogo no representa -------------------------------------------------------


def test_special_requirement_needs_a_technical_answer(
    catalog_db: sqlite3.Connection, case: Case
) -> None:
    desk = Desk(catalog_db, case, with_requirement("CONSTRAINT", "OTHER", "NACE MR0175"))
    assert desk.codes(1) == ["REQUIREMENT_UNMET"]
    with pytest.raises(NotAllowedError):
        resolve_requirement(desk.db, 1, Billing.INCLUDED, TERMS, SALES, "Seguro que cumple")
    resolve_requirement(desk.db, 1, Billing.CHARGED, TERMS, TECHNICAL, "Requiere ensayo externo")
    assert desk.codes(1) == []
    # El ensayo aparece como un servicio por cotizar.
    assert desk.codes(2) == ["MISSING_ATTRIBUTE", "NO_PRICE"]
    with pytest.raises(ServiceError, match="ya fue resuelto"):
        resolve_requirement(desk.db, 1, Billing.INCLUDED, TERMS, TECHNICAL, "Otra vez")


def test_represented_requirement_cannot_be_waved_through(desk: Desk) -> None:
    (certificate,) = desk.db.execute(
        "SELECT requirement_id FROM requirement WHERE kind = 'CERTIFICATE'"
    ).fetchone()
    with pytest.raises(ServiceError, match="no admite"):
        resolve_requirement(desk.db, certificate, Billing.INCLUDED, TERMS, TECHNICAL, "Motivo")


# Cotización -------------------------------------------------------------------------------------


def test_blocked_request_only_gives_a_draft(desk: Desk) -> None:
    quote = prepare_quote(desk.db, 1, TERMS, SALES)
    assert quote.status is QuoteStatus.DRAFT
    valve = quote.priced.lines[0]
    assert (valve.status, valve.note) == (QuoteLineStatus.NOT_QUOTED, "Pendiente: faltan datos")
    with pytest.raises(ServiceError, match="pendiente"):
        approve_quote(desk.db, quote.quote_id, APPROVER)


def test_exact_request_only_needs_approval(flange: Desk) -> None:
    """Escenario S02."""
    assert flange.status() == RequestStatus.READY
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    with pytest.raises(NotAllowedError):
        approve_quote(flange.db, quote.quote_id, SALES)
    approval = approve_quote(flange.db, quote.quote_id, APPROVER)
    assert approval.quote.status is QuoteStatus.APPROVED


def test_price_changes_invalidate_a_pending_quote(flange: Desk) -> None:
    """Cambia la lista de precios sin pasar por la revisión."""
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    flange.db.execute("UPDATE price SET unit_price_e4 = unit_price_e4 + 100")
    flange.db.commit()
    with pytest.raises(ServiceError, match="los datos cambiaron"):
        approve_quote(flange.db, quote.quote_id, APPROVER)
    flange.db.execute("UPDATE price SET valid_to = '2026-12-02'")
    flange.db.commit()
    with pytest.raises(ServiceError, match="línea 1, precio vencido"):
        approve_quote(flange.db, quote.quote_id, APPROVER)


def test_decision_returns_a_pending_quote_to_draft(flange: Desk) -> None:
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    flange.decide(1, DecisionType.SET_DISCOUNT, SALES, discount_bp=100)
    with pytest.raises(ServiceError, match="DRAFT"):
        approve_quote(flange.db, quote.quote_id, APPROVER)
    again = prepare_quote(flange.db, 1, TERMS, SALES)
    assert (again.quote_id, again.priced.quote_version) == (quote.quote_id, 1)


def test_revision_creates_a_version_and_keeps_the_approved_one(flange: Desk) -> None:
    first = prepare_quote(flange.db, 1, TERMS, SALES)
    approve_quote(flange.db, first.quote_id, APPROVER)
    flange.decide(1, DecisionType.SET_DISCOUNT, SALES, discount_bp=100)
    second = prepare_quote(flange.db, 1, TERMS, SALES)
    assert (second.priced.quote_number, second.priced.quote_version) == ("DEMO-2026-0001", 2)

    def statuses() -> list[str]:
        return [row[0] for row in flange.db.execute("SELECT status FROM quote ORDER BY version")]

    assert statuses() == ["APPROVED", "PENDING_APPROVAL"]
    approve_quote(flange.db, second.quote_id, APPROVER)
    assert statuses() == ["SUPERSEDED", "APPROVED"]
    old = quote_store.load_quote(flange.db, first.quote_id)
    assert old is not None
    assert old.priced == first.priced


def test_rejected_quote_can_be_prepared_again(flange: Desk) -> None:
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    reject_quote(flange.db, quote.quote_id, APPROVER, "Revisar margen")
    assert prepare_quote(flange.db, 1, TERMS, SALES).status is QuoteStatus.PENDING_APPROVAL


def test_approving_your_own_prices_leaves_a_warning(flange: Desk) -> None:
    flange.decide(1, DecisionType.SET_PRICE, APPROVER, unit_price_e4=400_000)
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    [warning] = approve_quote(flange.db, quote.quote_id, APPROVER).warnings
    event = flange.db.execute("SELECT after_json FROM audit_event WHERE action = 'APPROVE'")
    assert warning in event.fetchone()[0]


def test_approval_needs_a_customer(catalog_db: sqlite3.Connection, case: Case) -> None:
    desk = Desk(catalog_db, case, only("I2"), customer=None)
    quote = prepare_quote(desk.db, 1, TERMS, SALES)
    with pytest.raises(ServiceError, match="cliente"):
        approve_quote(desk.db, quote.quote_id, APPROVER)


def test_expired_offer_cannot_be_approved(flange: Desk) -> None:
    quote = prepare_quote(flange.db, 1, TERMS, SALES)
    # A las 04:00 UTC del 29 todavía es 28 en Lima, último día de la oferta.
    last_moment = datetime(2026, 12, 29, 4, tzinfo=UTC)
    late = replace(APPROVER, at=last_moment + timedelta(hours=2))
    with pytest.raises(ServiceError, match="vigencia"):
        approve_quote(flange.db, quote.quote_id, late)
    approve_quote(flange.db, quote.quote_id, replace(APPROVER, at=last_moment))


def test_date_without_tax_rate_stops(flange: Desk) -> None:
    with pytest.raises(ServiceError, match="0 tasas"):
        prepare_quote(flange.db, 1, QuoteTerms(date(2031, 1, 1), Currency.USD), SALES)
    assert flange.count("quote") == 0


def test_everything_excluded_gives_no_quote(flange: Desk) -> None:
    flange.decide(1, DecisionType.EXCLUDE, APPROVER)
    with pytest.raises(ServiceError, match="ninguna línea"):
        prepare_quote(flange.db, 1, TERMS, SALES)


def test_request_is_processed_only_once(desk: Desk, case: Case) -> None:
    extraction = ExtractionResult.model_validate_json(json.dumps(case["extraction"]))
    with pytest.raises(ServiceError, match="ya fue procesada"):
        process_extraction(desk.db, extraction, TERMS, at=NOW)
    decide_s01(desk.db, 1)
    assert desk.status() == RequestStatus.READY
