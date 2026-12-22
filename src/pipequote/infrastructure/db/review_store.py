"""Excepciones, decisiones y auditoría. Ninguna función confirma la transacción."""

import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import JsonValue

from pipequote.contracts import AuditEvent, ReviewDecision
from pipequote.contracts.enums import (
    ActorType,
    Billing,
    DecisionType,
    ExceptionCode,
    ExceptionStatus,
    RequirementNature,
    Role,
)
from pipequote.contracts.matching import AttributeConflict
from pipequote.domain.exceptions import Finding
from pipequote.infrastructure.db.connection import insert
from pipequote.infrastructure.db.request_store import timestamp


@dataclass(frozen=True)
class DecisionRow:
    decision_id: int
    decision_type: DecisionType
    candidate_id: int | None
    unit_price_e4: int | None
    discount_bp: int | None
    justification: str
    decided_by: int
    max_line_bp: int
    """Límite de descuento del rol de quien decidió."""


@dataclass(frozen=True)
class GlobalDiscountRow:
    discount_bp: int
    decided_by: int
    max_global_bp: int


@dataclass(frozen=True)
class ExceptionRow:
    exception_id: int
    request_id: int
    line_id: int | None
    code: ExceptionCode
    detail: dict[str, JsonValue]


@dataclass(frozen=True)
class RequirementRow:
    requirement_id: int
    request_id: int
    nature: RequirementNature
    attribute_code: str | None
    description: str
    billing: Billing


def user_role(connection: sqlite3.Connection, user_id: int) -> Role | None:
    row = connection.execute("SELECT role FROM app_user WHERE user_id = ?", (user_id,)).fetchone()
    return Role(row["role"]) if row else None


def add_audit_event(
    connection: sqlite3.Connection,
    *,
    at: datetime,
    user_id: int | None,
    entity: str,
    entity_id: int,
    action: str,
    before: dict[str, JsonValue] | None = None,
    after: dict[str, JsonValue] | None = None,
) -> None:
    event = AuditEvent(
        occurred_at=at,
        actor_type=ActorType.USER if user_id is not None else ActorType.SYSTEM,
        user_id=user_id,
        entity=entity,
        entity_id=str(entity_id),
        action=action,
        before=before,
        after=after,
    )
    insert(
        connection,
        "audit_event",
        occurred_at=timestamp(event.occurred_at),
        actor_type=event.actor_type,
        user_id=event.user_id,
        entity=event.entity,
        entity_id=event.entity_id,
        action=event.action,
        before_json=_json(event.before),
        after_json=_json(event.after),
    )


def _json(value: object) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True)


# Excepciones ------------------------------------------------------------------------------------


def open_exception(
    connection: sqlite3.Connection,
    request_id: int,
    line_id: int | None,
    finding: Finding,
    at: datetime,
) -> int:
    return insert(
        connection,
        "exception_case",
        request_id=request_id,
        line_id=line_id,
        code=finding.code,
        is_blocking=int(finding.is_blocking),
        owner_role=finding.owner,
        detail_json=_json(dict(finding.detail)),
        status=ExceptionStatus.OPEN,
        opened_at=timestamp(at),
    )


def close_exception(
    connection: sqlite3.Connection,
    exception_id: int,
    status: ExceptionStatus,
    *,
    at: datetime,
    user_id: int,
    note: str,
) -> None:
    connection.execute(
        """
        UPDATE exception_case
        SET status = ?, resolved_at = ?, resolved_by = ?, resolution_note = ?
        WHERE exception_id = ?
        """,
        (status, timestamp(at), user_id, note, exception_id),
    )


def open_exceptions(connection: sqlite3.Connection, request_id: int) -> list[ExceptionRow]:
    """Excepciones abiertas de toda la solicitud, de la más antigua a la más reciente."""
    rows = connection.execute(
        "SELECT * FROM exception_case WHERE request_id = ? AND status = 'OPEN' "
        "ORDER BY exception_id",
        (request_id,),
    )
    return [_exception_row(row) for row in rows]


def load_open_exception(connection: sqlite3.Connection, exception_id: int) -> ExceptionRow | None:
    row = connection.execute(
        "SELECT * FROM exception_case WHERE exception_id = ? AND status = 'OPEN'", (exception_id,)
    ).fetchone()
    return _exception_row(row) if row else None


def _exception_row(row: sqlite3.Row) -> ExceptionRow:
    return ExceptionRow(
        exception_id=row["exception_id"],
        request_id=row["request_id"],
        line_id=row["line_id"],
        code=ExceptionCode(row["code"]),
        detail=json.loads(row["detail_json"]),
    )


def sync_exceptions(
    connection: sqlite3.Connection,
    *,
    request_id: int,
    line_id: int | None,
    findings: Sequence[Finding],
    managed: Iterable[ExceptionCode],
    at: datetime,
    user_id: int | None,
    note: str,
) -> list[int]:
    """Abre lo nuevo y cierra lo que ya no ocurre. Devuelve las excepciones cerradas.

    Solo cierra los códigos de `managed`: los que se deducen del estado de la línea.
    """
    open_cases = {
        ExceptionCode(row["code"]): row
        for row in connection.execute(
            """
            SELECT * FROM exception_case
            WHERE request_id = ? AND line_id IS ? AND status = 'OPEN'
            """,
            (request_id, line_id),
        )
    }
    current = {finding.code: finding for finding in findings}
    for code, finding in current.items():
        detail = _json(dict(finding.detail)) or "{}"
        if code not in open_cases:
            open_exception(connection, request_id, line_id, finding, at)
        elif open_cases[code]["detail_json"] != detail:
            connection.execute(
                "UPDATE exception_case SET detail_json = ? WHERE exception_id = ?",
                (detail, open_cases[code]["exception_id"]),
            )

    managed = set(managed)
    resolved = [
        row["exception_id"]
        for code, row in open_cases.items()
        if code in managed and code not in current
    ]
    connection.executemany(
        """
        UPDATE exception_case
        SET status = 'RESOLVED', resolved_at = ?, resolved_by = ?, resolution_note = ?
        WHERE exception_id = ?
        """,
        [(timestamp(at), user_id, note, exception_id) for exception_id in resolved],
    )
    return resolved


def open_blocking_codes(connection: sqlite3.Connection, request_id: int) -> list[ExceptionCode]:
    rows = connection.execute(
        """
        SELECT code FROM exception_case
        WHERE request_id = ? AND status = 'OPEN' AND is_blocking = 1
        ORDER BY line_id, exception_id
        """,
        (request_id,),
    )
    return [ExceptionCode(row["code"]) for row in rows]


def load_conflicts(connection: sqlite3.Connection, line_id: int) -> list[AttributeConflict]:
    """Últimos valores contradictorios registrados. Quien llama descarta los ya corregidos."""
    row = connection.execute(
        """
        SELECT detail_json FROM exception_case
        WHERE line_id = ? AND code = 'SOURCE_CONFLICT'
        ORDER BY exception_id DESC LIMIT 1
        """,
        (line_id,),
    ).fetchone()
    if row is None:
        return []
    items = json.loads(row["detail_json"])["conflicts"]
    return [AttributeConflict.model_validate_json(json.dumps(item)) for item in items]


# Decisiones -------------------------------------------------------------------------------------


def load_decisions(connection: sqlite3.Connection, line_id: int) -> list[DecisionRow]:
    """Decisiones con efecto, de la más antigua a la más reciente."""
    rows = connection.execute(
        """
        SELECT d.*, coalesce(p.max_line_bp, 0) AS max_line_bp
        FROM line_decision AS d
        JOIN app_user AS u ON u.user_id = d.decided_by
        LEFT JOIN discount_policy AS p ON p.role = u.role
        WHERE d.line_id = ? AND d.voided_at IS NULL
        ORDER BY d.decision_id
        """,
        (line_id,),
    )
    return [
        DecisionRow(
            decision_id=row["decision_id"],
            decision_type=DecisionType(row["decision_type"]),
            candidate_id=row["candidate_id"],
            unit_price_e4=row["unit_price_e4"],
            discount_bp=row["discount_bp"],
            justification=row["justification"],
            decided_by=row["decided_by"],
            max_line_bp=row["max_line_bp"],
        )
        for row in rows
    ]


def add_decision(connection: sqlite3.Connection, decision: ReviewDecision) -> int:
    return insert(
        connection,
        "line_decision",
        line_id=decision.line_id,
        decision_type=decision.decision_type,
        candidate_id=decision.candidate_id,
        unit_price_e4=decision.unit_price_e4,
        discount_bp=decision.discount_bp,
        justification=decision.justification,
        decided_by=decision.decided_by,
        decided_at=timestamp(decision.decided_at),
    )


def void_decisions(
    connection: sqlite3.Connection, line_id: int, types: Iterable[DecisionType], at: datetime
) -> None:
    connection.executemany(
        """
        UPDATE line_decision SET voided_at = ?
        WHERE line_id = ? AND decision_type = ? AND voided_at IS NULL
        """,
        [(timestamp(at), line_id, decision_type) for decision_type in types],
    )


def add_global_discount(
    connection: sqlite3.Connection,
    *,
    request_id: int,
    discount_bp: int,
    justification: str,
    user_id: int,
    at: datetime,
) -> int:
    return insert(
        connection,
        "global_discount",
        request_id=request_id,
        discount_bp=discount_bp,
        justification=justification,
        decided_by=user_id,
        decided_at=timestamp(at),
    )


def load_global_discount(
    connection: sqlite3.Connection, request_id: int
) -> GlobalDiscountRow | None:
    row = connection.execute(
        """
        SELECT g.discount_bp, g.decided_by, coalesce(p.max_global_bp, 0) AS max_global_bp
        FROM global_discount AS g
        JOIN app_user AS u ON u.user_id = g.decided_by
        LEFT JOIN discount_policy AS p ON p.role = u.role
        WHERE g.request_id = ?
        ORDER BY g.global_discount_id DESC LIMIT 1
        """,
        (request_id,),
    ).fetchone()
    return GlobalDiscountRow(*row) if row else None


# Requisitos -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProposalRow:
    proposal_id: int
    line_id: int
    justification: str
    proposed_by: int


def add_exclusion_proposal(
    connection: sqlite3.Connection, line_id: int, justification: str, *, user_id: int, at: datetime
) -> int:
    return insert(
        connection,
        "exclusion_proposal",
        line_id=line_id,
        justification=justification,
        proposed_by=user_id,
        proposed_at=timestamp(at),
    )


def open_exclusion_proposal(connection: sqlite3.Connection, line_id: int) -> ProposalRow | None:
    row = connection.execute(
        "SELECT * FROM exclusion_proposal WHERE line_id = ? AND closed_at IS NULL", (line_id,)
    ).fetchone()
    if row is None:
        return None
    return ProposalRow(row["proposal_id"], line_id, row["justification"], row["proposed_by"])


def close_exclusion_proposal(connection: sqlite3.Connection, line_id: int, at: datetime) -> None:
    connection.execute(
        "UPDATE exclusion_proposal SET closed_at = ? WHERE line_id = ? AND closed_at IS NULL",
        (timestamp(at), line_id),
    )


def load_requirement(connection: sqlite3.Connection, requirement_id: int) -> RequirementRow | None:
    row = connection.execute(
        "SELECT * FROM requirement WHERE requirement_id = ?", (requirement_id,)
    ).fetchone()
    if row is None:
        return None
    return RequirementRow(
        requirement_id=row["requirement_id"],
        request_id=row["request_id"],
        nature=RequirementNature(row["nature"]),
        attribute_code=row["attribute_code"],
        description=row["description_raw"],
        billing=Billing(row["billing"]),
    )


def unmet_requirements(connection: sqlite3.Connection, line_id: int) -> list[str]:
    """Condiciones que ningún atributo representa y que nadie ha resuelto todavía."""
    rows = connection.execute(
        """
        SELECT r.description_raw
        FROM requirement AS r JOIN requirement_line AS l USING (requirement_id)
        WHERE l.line_id = ? AND r.nature = 'CONSTRAINT'
            AND r.attribute_code IS NULL AND r.billing = 'UNDECIDED'
        ORDER BY r.requirement_id
        """,
        (line_id,),
    )
    return [row["description_raw"] for row in rows]


def set_billing(connection: sqlite3.Connection, requirement_id: int, billing: Billing) -> None:
    connection.execute(
        "UPDATE requirement SET billing = ? WHERE requirement_id = ?", (billing, requirement_id)
    )
