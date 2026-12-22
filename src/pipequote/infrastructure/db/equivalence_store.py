"""Equivalencias entre valores técnicos. Ninguna función confirma la transacción."""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pipequote.contracts.enums import AttributeCode, EquivalenceRelation, EquivalenceStatus
from pipequote.infrastructure.db.connection import insert
from pipequote.infrastructure.db.request_store import timestamp


@dataclass(frozen=True)
class EquivalenceRow:
    """`approved_quotes`: cotizaciones ya aprobadas que se apoyaron en esta relación."""

    equivalence_id: int
    attribute_code: AttributeCode
    requested: str
    offered: str
    relation: EquivalenceRelation
    conditions: Mapping[str, Sequence[str]]
    source_reference: str
    status: EquivalenceStatus
    reviewed_by: str | None
    reviewed_at: str | None
    approved_quotes: Sequence[str]


def load_equivalences(connection: sqlite3.Connection) -> list[EquivalenceRow]:
    quotes: dict[int, list[str]] = {}
    for row in connection.execute(
        """
        SELECT DISTINCT c.equivalence_id, q.quote_number || ' v' || q.version AS name
        FROM match_check AS c
        JOIN quote_line AS l USING (candidate_id)
        JOIN quote AS q USING (quote_id)
        WHERE c.equivalence_id IS NOT NULL AND q.status = 'APPROVED'
        ORDER BY name
        """
    ):
        quotes.setdefault(row["equivalence_id"], []).append(row["name"])
    return [
        EquivalenceRow(
            equivalence_id=row["equivalence_id"],
            attribute_code=AttributeCode(row["attribute_code"]),
            requested=row["requested_value"],
            offered=row["offered_value"],
            relation=EquivalenceRelation(row["relation"]),
            conditions=json.loads(row["conditions_json"] or "{}"),
            source_reference=row["source_reference"],
            status=EquivalenceStatus(row["status"]),
            reviewed_by=row["display_name"],
            reviewed_at=row["reviewed_at"],
            approved_quotes=quotes.get(row["equivalence_id"], []),
        )
        for row in connection.execute(
            """
            SELECT e.*, u.display_name
            FROM norm_equivalence AS e LEFT JOIN app_user AS u ON u.user_id = e.reviewed_by
            ORDER BY e.equivalence_id DESC
            """
        )
    ]


def add_equivalence(
    connection: sqlite3.Connection,
    code: AttributeCode,
    requested: str,
    offered: str,
    relation: EquivalenceRelation,
    conditions: Mapping[str, Sequence[str]],
    source_reference: str,
) -> int:
    return insert(
        connection,
        "norm_equivalence",
        attribute_code=code,
        requested_value=requested,
        offered_value=offered,
        relation=relation,
        conditions_json=json.dumps(conditions, sort_keys=True) if conditions else None,
        source_reference=source_reference,
        status=EquivalenceStatus.PROPOSED,
    )


def approve(
    connection: sqlite3.Connection, equivalence_id: int, *, user_id: int, at: datetime
) -> None:
    connection.execute(
        """
        UPDATE norm_equivalence SET status = 'APPROVED', reviewed_by = ?, reviewed_at = ?
        WHERE equivalence_id = ?
        """,
        (user_id, timestamp(at), equivalence_id),
    )


def retire(connection: sqlite3.Connection, equivalence_id: int) -> None:
    """Conserva quién la había aprobado. Quién la retira queda en la auditoría."""
    connection.execute(
        "UPDATE norm_equivalence SET status = 'RETIRED' WHERE equivalence_id = ?",
        (equivalence_id,),
    )


def affected_lines(
    connection: sqlite3.Connection, code: AttributeCode, requested: str, offered: str
) -> list[int]:
    """Líneas de solicitudes sin cotización aprobada cuyo dictamen comparó esos dos valores."""
    rows = connection.execute(
        """
        SELECT DISTINCT m.line_id
        FROM match_check AS c
        JOIN match_candidate AS m USING (candidate_id)
        JOIN request_line AS l USING (line_id)
        JOIN request AS r USING (request_id)
        WHERE m.is_current = 1 AND r.status IN ('IN_REVIEW', 'READY')
            AND c.attribute_code = ? AND c.requested_value = ? AND c.offered_value = ?
        ORDER BY m.line_id
        """,
        (code, requested, offered),
    )
    return [row["line_id"] for row in rows]
