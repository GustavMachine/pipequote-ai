"""Lo que añade la interfaz: cliente, propuestas, equivalencias, consultas y configuración."""

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    CheckResult,
    DecisionType,
    EquivalenceRelation,
    EquivalenceStatus,
    LlmMode,
    QuoteStatus,
    RequestStatus,
    Role,
    Verdict,
)
from pipequote.infrastructure.db.request_store import load_candidates, load_lines
from pipequote.services.common import Actor, NotAllowedError, ServiceError
from pipequote.services.demo import _START, TERMS, decide_s01, load_s01, quote_s01
from pipequote.services.equivalences import (
    approve_equivalence,
    propose_equivalence,
    retire_equivalence,
)
from pipequote.services.intake import assign_customer
from pipequote.services.quotes import prepare_quote, render_quote
from pipequote.services.review import decline_exclusion, propose_exclusion, record_decision
from pipequote.services.views import (
    list_people,
    list_requests,
    load_comparison,
    load_equivalences,
    load_history,
    load_request_view,
    load_trace,
)
from pipequote.services.workspace import ReadingMode, demo_cases, load_workspace

LATER = _START + timedelta(hours=1)
SALES, TECHNICAL, APPROVER = (Actor(user_id, LATER) for user_id in (1, 2, 3))


@pytest.fixture
def s01(catalog_db: sqlite3.Connection, tmp_path: Path) -> sqlite3.Connection:
    assert load_s01(catalog_db, tmp_path) == 1
    return catalog_db


def line_id(db: sqlite3.Connection, number: int) -> int:
    return next(s.line.line_id for s in load_lines(db, 1) if s.line_no == number)


def std_is_sch40(db: sqlite3.Connection, actor: Actor = SALES, source: str = "Ficticia") -> int:
    return propose_equivalence(
        db,
        AttributeCode.SCHEDULE,
        "STD",
        "SCH 40",
        EquivalenceRelation.EQUIVALENT,
        source,
        actor,
        categories=[Category.PIPE],
        sizes=['4"'],
    )


# Cliente ----------------------------------------------------------------------------------------


def test_changing_customer_reverts_a_pending_quote(s01: sqlite3.Connection) -> None:
    decide_s01(s01, 1)
    assert prepare_quote(s01, 1, TERMS, SALES).status is QuoteStatus.PENDING_APPROVAL
    assign_customer(s01, 1, 2, TERMS, SALES)
    view = load_request_view(s01, 1, TERMS)
    assert view.customer_id == 2
    assert view.quotes[0].status is QuoteStatus.DRAFT
    assert prepare_quote(s01, 1, TERMS, SALES).priced.customer_name == view.customer_name


def test_customer_must_exist_and_role_must_allow(s01: sqlite3.Connection) -> None:
    with pytest.raises(ServiceError, match="no está registrado"):
        assign_customer(s01, 1, 99, TERMS, SALES)
    with pytest.raises(NotAllowedError):
        assign_customer(s01, 1, 2, TERMS, TECHNICAL)
    events = len(load_history(s01, 1))
    assign_customer(s01, 1, 1, TERMS, SALES)  # ya era el cliente: no ocurre nada
    assert len(load_history(s01, 1)) == events


# Exclusiones ------------------------------------------------------------------------------------


def test_proposal_changes_nothing_until_the_approver_decides(s01: sqlite3.Connection) -> None:
    valve = line_id(s01, 1)
    before = load_request_view(s01, 1, TERMS)
    propose_exclusion(s01, valve, SALES, "El cliente no sabe el trim")
    after = load_request_view(s01, 1, TERMS)
    assert after.proposals == {valve: "El cliente no sabe el trim"}
    assert after.issues == before.issues
    assert list_requests(s01)[0].pending[Role.APPROVER] == 1
    with pytest.raises(ServiceError, match="ya hay una propuesta"):
        propose_exclusion(s01, valve, TECHNICAL, "otra")

    record_decision(s01, valve, DecisionType.EXCLUDE, TERMS, APPROVER, "Trim pendiente")
    assert load_request_view(s01, 1, TERMS).proposals == {}
    with pytest.raises(ServiceError, match="ya está excluida"):
        propose_exclusion(s01, valve, SALES, "otra vez")


def test_declined_proposal_keeps_the_line(s01: sqlite3.Connection) -> None:
    valve = line_id(s01, 1)
    with pytest.raises(NotAllowedError):
        propose_exclusion(s01, valve, APPROVER, "no propone: decide")
    with pytest.raises(ServiceError, match="no hay una propuesta"):
        decline_exclusion(s01, valve, APPROVER, "nada")
    propose_exclusion(s01, valve, TECHNICAL, "motivo")
    with pytest.raises(NotAllowedError):
        decline_exclusion(s01, valve, SALES, "no le corresponde")
    decline_exclusion(s01, valve, APPROVER, "Pedir el dato al cliente")
    view = load_request_view(s01, 1, TERMS)
    assert view.proposals == {}
    assert not view.lines[0].state.is_excluded
    propose_exclusion(s01, valve, SALES, "se puede volver a proponer")


# Equivalencias ----------------------------------------------------------------------------------


def test_equivalence_only_matters_once_approved(s01: sqlite3.Connection) -> None:
    number = std_is_sch40(s01)

    def schedule_results() -> set[CheckResult]:
        pipe = load_request_view(s01, 1, TERMS).lines[2]
        return {
            check.result
            for candidate in load_comparison(s01, pipe)
            for check in candidate.checks
            if check.attribute_code is AttributeCode.SCHEDULE and check.offered == "SCH:40"
        }

    assert schedule_results() == {CheckResult.NOT_COMPARABLE}
    with pytest.raises(NotAllowedError):
        approve_equivalence(s01, number, TERMS, SALES, "no le corresponde")
    assert approve_equivalence(s01, number, TERMS, TECHNICAL, "Prueba") == 1
    assert schedule_results() == {CheckResult.EQUIVALENT}
    # Pasa a ser la primera alternativa, pero sigue exigiendo que un técnico la acepte.
    pipe = load_request_view(s01, 1, TERMS).lines[2]
    first = load_comparison(s01, pipe)[0]
    assert "-S40-" in first.sku
    assert first.state.verdict is Verdict.REVIEW_REQUIRED
    with pytest.raises(ServiceError, match="solo se aprueba"):
        approve_equivalence(s01, number, TERMS, TECHNICAL, "dos veces")
    assert retire_equivalence(s01, number, TERMS, TECHNICAL, "Era un error") == 1
    assert schedule_results() == {CheckResult.NOT_COMPARABLE}
    assert load_equivalences(s01)[0].reviewed_by == "Demo Técnico"


def test_new_knowledge_expires_decisions_of_the_affected_line_only(
    s01: sqlite3.Connection,
) -> None:
    decide_s01(s01, 1)
    approve_equivalence(s01, std_is_sch40(s01), TERMS, TECHNICAL, "Prueba")
    view = load_request_view(s01, 1, TERMS)
    assert view.lines[2].decisions == []
    assert view.lines[3].decisions != []
    assert view.status is RequestStatus.IN_REVIEW


def test_approved_quote_keeps_its_content_and_is_flagged(
    catalog_db: sqlite3.Connection, tmp_path: Path
) -> None:
    number = std_is_sch40(catalog_db)
    approve_equivalence(catalog_db, number, TERMS, TECHNICAL, "Prueba")
    approval = quote_s01(catalog_db, tmp_path)
    assert retire_equivalence(catalog_db, number, TERMS, TECHNICAL, "Nueva edición") == 0
    [row] = load_equivalences(catalog_db)
    assert row.status is EquivalenceStatus.RETIRED
    assert row.approved_quotes == ["DEMO-2026-0001 v1"]
    assert load_request_view(catalog_db, 1, TERMS).quotes[0] == approval.quote


def test_equivalence_needs_source_and_known_different_values(s01: sqlite3.Connection) -> None:
    with pytest.raises(ServiceError, match="cláusula"):
        std_is_sch40(s01, source="  ")
    with pytest.raises(NotAllowedError):
        std_is_sch40(s01, APPROVER)
    std_is_sch40(s01)
    with pytest.raises(ServiceError, match="ya existe"):
        std_is_sch40(s01)
    for offered, problem in (("inventado", "reconocido"), ("STD", "mismo")):
        with pytest.raises(ServiceError, match=problem):
            propose_equivalence(
                s01,
                AttributeCode.SCHEDULE,
                "STD",
                offered,
                EquivalenceRelation.EQUIVALENT,
                "x",
                SALES,
            )


# Consultas --------------------------------------------------------------------------------------


def test_request_list_counts_what_is_pending_for_each_role(s01: sqlite3.Connection) -> None:
    [summary] = list_requests(s01)
    view = load_request_view(s01, 1, TERMS)
    for role in Role:
        assert summary.pending[role] == sum(i.policy.owner is role for i in view.blocking)
    assert summary.pending[Role.TECHNICAL] > 0
    decide_s01(s01, 1)
    prepare_quote(s01, 1, TERMS, SALES)
    [summary] = list_requests(s01)
    assert summary.pending == {Role.SALES: 0, Role.TECHNICAL: 0, Role.APPROVER: 1}


def test_view_tells_a_handwritten_answer_from_a_model(s01: sqlite3.Connection) -> None:
    interpretation = load_request_view(s01, 1, TERMS).interpretation
    assert interpretation is not None
    assert interpretation.is_handwritten
    assert interpretation.mode is LlmMode.RECORDED


def test_history_and_trace_reach_the_source(catalog_db: sqlite3.Connection, tmp_path: Path) -> None:
    quote = quote_s01(catalog_db, tmp_path).quote
    history = load_history(catalog_db, 1)
    assert [event.action for event in history][:2] == ["RECEIVED", "EVALUATED"]
    assert history[-1].action == "APPROVE"
    assert {event.line_no for event in history} >= {None, 1, 3, 4, 5}
    (total,) = catalog_db.execute("SELECT count(*) FROM audit_event").fetchone()
    assert len(history) == total

    flange = load_trace(catalog_db, quote.quote_id)[1]
    assert flange.line_no == 2
    assert {step.row_no for step in flange.steps if step.filename} == {3}
    certificate = next(step for step in flange.steps if step.attribute == "Certificado de material")
    assert certificate.filename is None  # del cuerpo del correo
    assert "3.1" in (certificate.quote or "")


def test_unknown_request_is_explained(catalog_db: sqlite3.Connection) -> None:
    with pytest.raises(ServiceError, match="no existe"):
        load_request_view(catalog_db, 5, TERMS)


def test_draft_is_rendered_with_its_mark(s01: sqlite3.Connection) -> None:
    quote = prepare_quote(s01, 1, TERMS, SALES)
    name, xlsx, pdf = render_quote(s01, quote.quote_id)
    assert name.endswith("-BORRADOR")
    assert xlsx.startswith(b"PK")
    assert pdf.startswith(b"%PDF")
    assert load_candidates(s01, line_id(s01, 3))


# Configuración ----------------------------------------------------------------------------------


def write_config(path: Path, mode: str, demo_date: str) -> Path:
    config = path / "app.toml"
    config.write_text(
        f'mode = "{mode}"\n{demo_date}\n[storage]\ndatabase = "{(path / "a.db").as_posix()}"\n'
        f'originals = "{(path / "o").as_posix()}"\n[quote]\ncurrency = "USD"\nvalidity_days = 10\n',
        encoding="utf-8",
    )
    return config


def test_project_configuration_is_safe_by_default() -> None:
    workspace = load_workspace()
    assert workspace.mode is ReadingMode.RECORDED
    assert workspace.terms() == TERMS
    assert demo_cases()[0].code == "S01"


def test_workspace_creates_the_database_once(tmp_path: Path) -> None:
    workspace = load_workspace(write_config(tmp_path, "RECORDED", "demo_date = 2026-12-18"))
    workspace.prepare()
    workspace.prepare()
    with workspace.open() as connection:
        assert len(list_people(connection)) == 3
        request_id = load_s01(connection, workspace.originals)
        assert load_request_view(connection, request_id, workspace.terms()).lines


def test_live_mode_refuses_a_simulated_date(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="demo_date"):
        load_workspace(write_config(tmp_path, "LIVE", "demo_date = 2026-12-18"))
    assert load_workspace(write_config(tmp_path, "LIVE", "")).demo_date is None
