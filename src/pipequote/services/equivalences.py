"""Equivalencias generales entre valores técnicos (docs/05, §6).

Aceptar una sustitución en una línea no crea ninguna: se proponen con su fuente y solo influyen en
los dictámenes cuando un técnico las aprueba.
"""

import sqlite3
from collections.abc import Iterable, Sequence

from pydantic import JsonValue

from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    EquivalenceRelation,
    EquivalenceStatus,
)
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import user_attribute
from pipequote.domain.review import CAN_APPROVE_EQUIVALENCE, CAN_CORRECT_DATA
from pipequote.infrastructure.db import equivalence_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.infrastructure.db.equivalence_store import EquivalenceRow
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.services.common import Actor, QuoteTerms, ServiceError, require_role, require_text
from pipequote.services.review import recompare_lines


def propose_equivalence(
    connection: sqlite3.Connection,
    code: AttributeCode,
    requested: str,
    offered: str,
    relation: EquivalenceRelation,
    source_reference: str,
    actor: Actor,
    *,
    categories: Sequence[Category] = (),
    sizes: Iterable[str] = (),
) -> int:
    """Registra una relación dirigida: lo ofrecido frente a lo pedido, no al revés."""
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        if not source_reference.strip():
            raise ServiceError("falta la norma, edición y cláusula que lo sustenta")
        knowledge = load_knowledge(connection)
        pair = [_canonical(code, value, knowledge) for value in (requested, offered)]
        if pair[0] == pair[1]:
            raise ServiceError("los dos valores son el mismo: no hace falta una equivalencia")
        conditions: dict[str, list[str]] = {}
        if categories:
            conditions["category"] = [str(category) for category in categories]
        if nps := [_canonical(AttributeCode.NPS, size, knowledge) for size in sizes]:
            conditions[AttributeCode.NPS] = nps
        for row in equivalence_store.load_equivalences(connection):
            same = (row.attribute_code, row.requested, row.offered, dict(row.conditions))
            if row.status is not EquivalenceStatus.RETIRED and same == (code, *pair, conditions):
                raise ServiceError(f"ya existe, es la n.º {row.equivalence_id}")
        equivalence_id = equivalence_store.add_equivalence(
            connection, code, pair[0], pair[1], relation, conditions, source_reference.strip()
        )
        after: dict[str, JsonValue] = {
            "attribute_code": code,
            "requested": pair[0],
            "offered": pair[1],
            "relation": relation,
            "source_reference": source_reference.strip(),
        }
        _audit(connection, actor, equivalence_id, "PROPOSE_EQUIVALENCE", after)
        return equivalence_id


def approve_equivalence(
    connection: sqlite3.Connection,
    equivalence_id: int,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> int:
    """La firma quien contrastó la norma. Devuelve cuántas líneas se volvieron a comparar."""
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE_EQUIVALENCE)
        row = _load(connection, equivalence_id)
        if row.status is not EquivalenceStatus.PROPOSED:
            raise ServiceError("solo se aprueba una equivalencia propuesta")
        equivalence_store.approve(connection, equivalence_id, user_id=actor.user_id, at=actor.at)
        return _apply(connection, row, terms, actor, reason, "APPROVE_EQUIVALENCE")


def retire_equivalence(
    connection: sqlite3.Connection,
    equivalence_id: int,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> int:
    """Deja de aplicarse. Las cotizaciones aprobadas no cambian, pero se siguen señalando."""
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE_EQUIVALENCE)
        row = _load(connection, equivalence_id)
        if row.status is EquivalenceStatus.RETIRED:
            raise ServiceError("ya estaba retirada")
        equivalence_store.retire(connection, equivalence_id)
        return _apply(connection, row, terms, actor, reason, "RETIRE_EQUIVALENCE")


def _apply(
    connection: sqlite3.Connection,
    row: EquivalenceRow,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
    action: str,
) -> int:
    note = require_text(reason)
    _audit(connection, actor, row.equivalence_id, action, {"reason": note})
    if action == "RETIRE_EQUIVALENCE" and row.status is EquivalenceStatus.PROPOSED:
        return 0
    lines = equivalence_store.affected_lines(
        connection, row.attribute_code, row.requested, row.offered
    )
    verb = "aprobada" if action == "APPROVE_EQUIVALENCE" else "retirada"
    why = f"Equivalencia n.º {row.equivalence_id} {verb}: {note}"
    recompare_lines(connection, lines, terms, actor, why)
    return len(lines)


def _load(connection: sqlite3.Connection, equivalence_id: int) -> EquivalenceRow:
    for row in equivalence_store.load_equivalences(connection):
        if row.equivalence_id == equivalence_id:
            return row
    raise ServiceError("la equivalencia no existe")


def _canonical(code: AttributeCode, value: str, knowledge: Knowledge) -> str:
    attribute = user_attribute(code, value, knowledge) if value.strip() else None
    if attribute is None or attribute.norm_value is None:
        raise ServiceError(f"«{value}» no es un valor reconocido de {code}")
    return attribute.norm_value


def _audit(
    connection: sqlite3.Connection,
    actor: Actor,
    equivalence_id: int,
    action: str,
    after: dict[str, JsonValue],
) -> None:
    review_store.add_audit_event(
        connection,
        at=actor.at,
        user_id=actor.user_id,
        entity="norm_equivalence",
        entity_id=equivalence_id,
        action=action,
        after=after,
    )
