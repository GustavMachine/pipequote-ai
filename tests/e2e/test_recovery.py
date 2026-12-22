"""Fallos a mitad de camino: nada queda a medias y siempre se puede volver a intentar."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pipequote.contracts.enums import ExceptionCode, QuoteStatus, RequestStatus
from pipequote.infrastructure.db import quote_store, request_store, review_store
from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.llm import RecordedExtractor, load_settings
from pipequote.infrastructure.llm.openai_client import KEY_VARIABLE
from pipequote.services.common import Actor, ServiceError
from pipequote.services.demo import TERMS
from pipequote.services.extraction import ExtractionUnavailableError, extract_request
from pipequote.services.intake import dismiss_reading_issue, receive_email
from pipequote.services.quotes import approve_quote, export_quote, prepare_quote
from pipequote.services.review import set_global_discount
from pipequote.services.workspace import load_workspace

NOW = datetime(2026, 12, 18, 16, tzinfo=UTC)
SALES, APPROVER = Actor(1, NOW), Actor(3, NOW)


class PowerCutError(Exception):
    """No es un error previsto por el programa: imita un corte en cualquier punto."""


def content(db: sqlite3.Connection) -> list[str]:
    """Toda la base, salvo el registro de llamadas: una llamada hecha se anota pase lo que pase."""
    return [line for line in db.iterdump() if 'INTO "llm_call"' not in line]


def test_a_cut_in_any_step_leaves_nothing_half_done(
    catalog_db: sqlite3.Connection, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La auditoría es lo último que escribe cada paso, así que ahí se corta."""
    db = catalog_db
    email = (root / "data/demo/cases/s06.eml").read_bytes()
    recorded = RecordedExtractor(root / "data/demo/recordings")

    def page() -> int:
        return review_store.open_exceptions(db, 1)[0].exception_id

    steps: list[Callable[[], object]] = [
        lambda: receive_email(db, email, tmp_path, SALES, is_synthetic=True, customer_id=1),
        lambda: dismiss_reading_issue(db, page(), SALES, "Es un croquis"),
        lambda: extract_request(db, 1, recorded, load_settings(), TERMS, at=NOW),
        lambda: set_global_discount(db, 1, 200, TERMS, SALES, "Cliente frecuente"),
        lambda: prepare_quote(db, 1, TERMS, SALES),
        lambda: approve_quote(db, 1, APPROVER),
    ]

    def cut(*args: object, **kwargs: object) -> None:
        raise PowerCutError

    for step in steps:
        before = content(db)
        with monkeypatch.context() as patch:
            patch.setattr(review_store, "add_audit_event", cut)
            with pytest.raises(PowerCutError):
                step()
        assert content(db) == before
        step()
        assert content(db) != before
    assert request_store.load_request(db, 1).status is RequestStatus.QUOTED  # type: ignore[union-attr]


def ready_quote(catalog_db: sqlite3.Connection, root: Path, directory: Path) -> Path:
    """Base en disco con S02 pendiente de aprobar."""
    path = directory / "app.db"
    with closing(connect(path)) as db:
        catalog_db.backup(db)
        email = (root / "data/demo/cases/s02.eml").read_bytes()
        receive_email(db, email, directory, SALES, is_synthetic=True, customer_id=1)
        recorded = RecordedExtractor(root / "data/demo/recordings")
        extract_request(db, 1, recorded, load_settings(), TERMS, at=NOW)
        prepare_quote(db, 1, TERMS, SALES)
    return path


def test_two_people_cannot_approve_the_same_quote(
    catalog_db: sqlite3.Connection, root: Path, tmp_path: Path
) -> None:
    path = ready_quote(catalog_db, root, tmp_path)
    with closing(connect(path)) as one, closing(connect(path)) as other:
        seen = quote_store.load_quote(other, 1)
        assert seen is not None
        assert seen.status is QuoteStatus.PENDING_APPROVAL
        approve_quote(one, 1, APPROVER)
        with pytest.raises(ServiceError, match="APPROVED"):
            approve_quote(other, 1, APPROVER)
        approvals = other.execute("SELECT count(*) FROM audit_event WHERE action = 'APPROVE'")
        assert approvals.fetchone()[0] == 1


def test_a_change_made_elsewhere_stops_the_approval(
    catalog_db: sqlite3.Connection, root: Path, tmp_path: Path
) -> None:
    path = ready_quote(catalog_db, root, tmp_path)
    with closing(connect(path)) as one, closing(connect(path)) as other:
        set_global_discount(one, 1, 100, TERMS, SALES, "Último momento")
        with pytest.raises(ServiceError, match="DRAFT"):
            approve_quote(other, 1, APPROVER)


def test_documents_can_be_made_again_after_a_failed_download(
    catalog_db: sqlite3.Connection, root: Path, tmp_path: Path
) -> None:
    """Se generan siempre desde la versión congelada: perder el archivo no pierde la oferta."""
    path = ready_quote(catalog_db, root, tmp_path)
    with closing(connect(path)) as db:
        approve_quote(db, 1, APPROVER)
        before = content(db)
        blocked = tmp_path / "archivo"
        blocked.write_text("no es una carpeta", encoding="utf-8")
        with pytest.raises(OSError, match="archivo"):
            export_quote(db, 1, blocked)
        xlsx, pdf = export_quote(db, 1, tmp_path / "salida")
        assert xlsx.stat().st_size > 0
        assert pdf.stat().st_size > 0
        assert content(db) == before


def test_live_mode_without_a_key_offers_manual_capture(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin clave no hay llamada, pero tampoco un error inesperado: la solicitud sigue viva."""
    config = tmp_path / "app.toml"
    config.write_text(
        f'mode = "LIVE"\n[storage]\ndatabase = "{(tmp_path / "a.db").as_posix()}"\n'
        f'originals = "{(tmp_path / "o").as_posix()}"\n[quote]\ncurrency = "USD"\n'
        "validity_days = 10\n",
        encoding="utf-8",
    )
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    workspace = load_workspace(config)
    workspace.prepare()
    with workspace.open() as db:
        email = (root / "data/demo/cases/s12.eml").read_bytes()
        receive_email(db, email, workspace.originals, SALES, is_synthetic=True)
        with pytest.raises(ExtractionUnavailableError, match=KEY_VARIABLE):
            workspace.interpret(db, 1)
        request = request_store.load_request(db, 1)
        assert request is not None
        assert request.status is RequestStatus.PARSED
        assert ExceptionCode.EXTRACTION_INVALID not in review_store.open_blocking_codes(db, 1)
