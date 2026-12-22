"""Lo que una persona añade cuando la extracción falta o quedó incompleta (docs/07, §2)."""

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    ExceptionCode,
    ExceptionStatus,
    LineType,
    RequestStatus,
    RequirementKind,
    RequirementNature,
    Uom,
)
from pipequote.contracts.matching import NormalizedAttribute, NormalizedLine
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import reinterpret, user_attribute
from pipequote.domain.review import CAN_CORRECT_DATA
from pipequote.infrastructure.db import request_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.services.common import Actor, QuoteTerms, ServiceError, require_role, require_text
from pipequote.services.evaluation import evaluate_line, refresh
from pipequote.services.review import require_interpretable

_REVIEWABLE = {RequestStatus.IN_REVIEW, RequestStatus.READY, RequestStatus.QUOTED}
_ISSUE_CODES = {ExceptionCode.EVIDENCE_NOT_FOUND, ExceptionCode.UNREFERENCED_ROW}


@dataclass(frozen=True)
class ManualProduct:
    """Producto escrito por una persona. Lo que no sepa se omite: quedará como dato pendiente."""

    description: str
    category: Category | None
    quantity_e3: int | None = None
    uom: Uom | None = None
    attributes: Mapping[AttributeCode, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ManualService:
    """Servicio que se cotiza aparte, como pintura o transporte."""

    description: str
    kind: RequirementKind


type ManualLine = ManualProduct | ManualService


def capture_request(
    connection: sqlite3.Connection,
    request_id: int,
    lines: Sequence[ManualLine],
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> list[int]:
    """Sustituye a la extracción completa, por ejemplo si la API no responde."""
    if not any(isinstance(line, ManualProduct) for line in lines):
        raise ServiceError("falta al menos un producto")
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        require_interpretable(connection, request_id, is_manual=True)
        for issue in review_store.open_exceptions(connection, request_id):
            if issue.code is ExceptionCode.EXTRACTION_INVALID:
                _close(connection, issue, ExceptionStatus.RESOLVED, actor, reason)
        return _add_lines(connection, request_id, lines, terms, actor, reason, "CAPTURE_REQUEST")


def add_line(
    connection: sqlite3.Connection,
    request_id: int,
    line: ManualLine,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
    *,
    resolves: int | None = None,
) -> int:
    """Añade lo que la extracción pasó por alto. `resolves` es el aviso que lo señaló."""
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        _require_reviewable(connection, request_id)
        if resolves is not None:
            issue = _load_issue(connection, resolves)
            if issue.request_id != request_id:
                raise ServiceError("ese aviso es de otra solicitud")
            _close(connection, issue, ExceptionStatus.RESOLVED, actor, reason)
        [line_id] = _add_lines(connection, request_id, [line], terms, actor, reason, "ADD_LINE")
        return line_id


def settle_extraction_issue(
    connection: sqlite3.Connection,
    exception_id: int,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Cierra un aviso ya revisado contra el original: no aplica, o el dato ya se corrigió.

    Solo cierra el aviso. Si a la línea le falta un dato crítico, ese bloqueo continúa.
    """
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        issue = _load_issue(connection, exception_id)
        _close(connection, issue, ExceptionStatus.DISMISSED, actor, reason)
        _finish(connection, issue.request_id, terms, actor, reason)


# Piezas internas --------------------------------------------------------------------------------


def _require_reviewable(connection: sqlite3.Connection, request_id: int) -> None:
    request = request_store.load_request(connection, request_id)
    if request is None:
        raise ServiceError("la solicitud no existe")
    if request.status not in _REVIEWABLE:
        raise ServiceError("la solicitud todavía no se ha interpretado")


def _load_issue(connection: sqlite3.Connection, exception_id: int) -> review_store.ExceptionRow:
    issue = review_store.load_open_exception(connection, exception_id)
    if issue is None or issue.code not in _ISSUE_CODES:
        raise ServiceError("no es un aviso de extracción pendiente")
    return issue


def _close(
    connection: sqlite3.Connection,
    issue: review_store.ExceptionRow,
    status: ExceptionStatus,
    actor: Actor,
    reason: str,
) -> None:
    note = require_text(reason)
    review_store.close_exception(
        connection, issue.exception_id, status, at=actor.at, user_id=actor.user_id, note=note
    )
    review_store.add_audit_event(
        connection,
        at=actor.at,
        user_id=actor.user_id,
        entity="exception_case",
        entity_id=issue.exception_id,
        action=status,
        after={"code": issue.code, "reason": note},
    )


def _add_lines(
    connection: sqlite3.Connection,
    request_id: int,
    lines: Sequence[ManualLine],
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
    action: str,
) -> list[int]:
    knowledge = load_knowledge(connection)
    line_ids = []
    for line in lines:
        if isinstance(line, ManualService):
            line_id = _add_service(connection, request_id, line)
        else:
            line_id = request_store.add_product_line(
                connection, request_id, _normalize(line, knowledge)
            )
            found = request_store.load_line(connection, line_id)
            assert found is not None  # noqa: S101 - se acaba de guardar
            evaluate_line(connection, found[1].line, knowledge, terms, actor.at)
        line_ids.append(line_id)
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="request_line",
            entity_id=line_id,
            action=action,
            after={"description": line.description, "reason": require_text(reason)},
        )
    _finish(connection, request_id, terms, actor, reason)
    return line_ids


def _add_service(connection: sqlite3.Connection, request_id: int, line: ManualService) -> int:
    description = _description(line)
    requirement_id = request_store.add_requirement(
        connection, request_id, RequirementNature.SERVICE, line.kind, description, Billing.UNDECIDED
    )
    return request_store.add_service_line(connection, request_id, requirement_id, description)


def _normalize(line: ManualProduct, knowledge: Knowledge) -> NormalizedLine:
    if line.quantity_e3 is not None and line.quantity_e3 <= 0:
        raise ServiceError("la cantidad debe ser mayor que cero")
    attributes: list[NormalizedAttribute] = []
    for code, value in line.attributes.items():
        attribute = user_attribute(code, value, knowledge)
        if attribute is None:
            raise ServiceError(f"«{value}» no es un valor reconocido de {code}")
        attributes.append(attribute)
    return NormalizedLine(
        line_id=1,  # provisional: el definitivo lo asigna la base
        source_ref="MANUAL",
        line_type=LineType.PRODUCT,
        category_code=line.category,
        description_raw=_description(line),
        quantity_raw=None,
        quantity_e3=line.quantity_e3,
        uom_raw=None,
        uom=line.uom,
        attributes=reinterpret(line.category, attributes, knowledge),
    )


def _description(line: ManualLine) -> str:
    if not line.description.strip():
        raise ServiceError("falta la descripción")
    return line.description.strip()


def _finish(
    connection: sqlite3.Connection, request_id: int, terms: QuoteTerms, actor: Actor, reason: str
) -> None:
    refresh(
        connection,
        request_id,
        load_knowledge(connection),
        terms,
        at=actor.at,
        user_id=actor.user_id,
        note=require_text(reason),
    )
