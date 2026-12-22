"""Interpretación de la solicitud y decisiones de las personas (M07)."""

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime

from pydantic import JsonValue

from pipequote.contracts import ExtractionResult, ReviewDecision
from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    DecisionType,
    ExceptionCode,
    LineType,
    RequestStatus,
    RequirementNature,
    Role,
    Uom,
)
from pipequote.contracts.matching import AttributeConflict, NormalizedAttribute, NormalizedLine
from pipequote.domain.exceptions import CATALOG, Finding
from pipequote.domain.extraction_check import Issue
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import normalize_request, reinterpret, user_attribute
from pipequote.domain.review import (
    CAN_APPROVE,
    CAN_CONFIRM_REQUIREMENT,
    CAN_CORRECT_DATA,
    CAN_PROPOSE_EXCLUSION,
    CAN_SET_AMOUNTS,
    DECISION_ROLES,
    decision_problem,
    selected_candidate,
)
from pipequote.infrastructure.db import request_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.services.common import Actor, QuoteTerms, ServiceError, require_role, require_text
from pipequote.services.evaluation import evaluate_line, refresh, view_line

_SELECTION = (DecisionType.SELECT_PRODUCT, DecisionType.ACCEPT_SUBSTITUTE)
_AMOUNTS = (DecisionType.SET_PRICE, DecisionType.SET_DISCOUNT)


# Entrada ----------------------------------------------------------------------------------------


def require_interpretable(
    connection: sqlite3.Connection, request_id: int, *, is_manual: bool = False
) -> None:
    """Interpretar antes de resolver la lectura dejaría fuera lo que aún falta leer."""
    request = request_store.load_request(connection, request_id)
    if request is None:
        raise ServiceError("la solicitud no existe")
    if request.status not in {RequestStatus.PARSED, RequestStatus.MANUAL_ENTRY}:
        raise ServiceError(
            f"la solicitud ya fue procesada o no se puede interpretar (estado {request.status})"
        )
    pending = set(review_store.open_blocking_codes(connection, request_id))
    if is_manual:
        # Es justo lo que la captura manual resuelve.
        pending.discard(ExceptionCode.EXTRACTION_INVALID)
    if pending:
        labels = ", ".join(sorted(CATALOG[code].label for code in pending))
        raise ServiceError(f"primero hay que resolver: {labels}")


def process_extraction(
    connection: sqlite3.Connection,
    extraction: ExtractionResult,
    terms: QuoteTerms,
    *,
    at: datetime,
    issues: Sequence[Issue] = (),
) -> None:
    """Normaliza, compara y abre excepciones. Deja la solicitud lista para revisar.

    `issues` es lo que la comprobación de la extracción descartó o echó en falta.
    """
    request_id = extraction.request_id
    with transaction(connection):
        require_interpretable(connection, request_id)
        knowledge = load_knowledge(connection)
        normalized = normalize_request(extraction, knowledge)
        line_ids = request_store.save_normalized(connection, normalized)
        _save_conflicts(connection, request_id, normalized.conflicts, line_ids, at)
        refs = {line.source_ref: line_ids[line.line_id] for line in normalized.lines}
        for issue in issues:
            line_id = refs[issue.item_ref] if issue.item_ref else None
            finding = Finding(issue.code, issue.detail)
            review_store.open_exception(connection, request_id, line_id, finding, at)
        for stored in request_store.load_lines(connection, request_id):
            evaluate_line(connection, stored.line, knowledge, terms, at)
        refresh(connection, request_id, knowledge, terms, at=at, user_id=None, note="proceso")
        review_store.add_audit_event(
            connection,
            at=at,
            user_id=None,
            entity="request",
            entity_id=request_id,
            action="EVALUATED",
            after={"lines": len(line_ids), "ruleset_version": normalized.ruleset_version},
        )


def _save_conflicts(
    connection: sqlite3.Connection,
    request_id: int,
    conflicts: list[AttributeConflict],
    line_ids: Mapping[int, int],
    at: datetime,
) -> None:
    """La excepción es el único lugar donde se guardan los valores que se contradicen."""
    by_line: dict[int, list[JsonValue]] = {}
    for conflict in conflicts:
        line_id = line_ids[conflict.line_id]
        detail = conflict.model_copy(update={"line_id": line_id}).model_dump(mode="json")
        by_line.setdefault(line_id, []).append(detail)
    for line_id, details in by_line.items():
        review_store.sync_exceptions(
            connection,
            request_id=request_id,
            line_id=line_id,
            findings=[Finding(ExceptionCode.SOURCE_CONFLICT, {"conflicts": details})],
            managed=(),
            at=at,
            user_id=None,
            note="proceso",
        )


# Decisiones -------------------------------------------------------------------------------------


def record_decision(
    connection: sqlite3.Connection,
    line_id: int,
    decision_type: DecisionType,
    terms: QuoteTerms,
    actor: Actor,
    justification: str,
    *,
    candidate_id: int | None = None,
    unit_price_e4: int | None = None,
    discount_bp: int | None = None,
) -> ReviewDecision:
    """Registra una decisión e informa qué excepciones resolvió.

    Si cambia el producto elegido, el precio manual y el descuento anteriores dejan de valer.
    """
    with transaction(connection):
        require_role(connection, actor, DECISION_ROLES[decision_type])
        request_id, stored = _line(connection, line_id)
        knowledge = load_knowledge(connection)
        state = view_line(connection, stored, knowledge, terms).state
        if problem := decision_problem(state, decision_type, candidate_id):
            raise ServiceError(problem)
        # El contrato rechaza los campos que no corresponden al tipo de decisión.
        decision = ReviewDecision(
            request_id=request_id,
            line_id=line_id,
            decision_type=decision_type,
            candidate_id=candidate_id,
            unit_price_e4=unit_price_e4,
            discount_bp=discount_bp,
            justification=require_text(justification),
            resolves_exceptions=[],
            decided_by=actor.user_id,
            decided_at=actor.at,
        )
        if decision_type in _SELECTION or candidate_id == state.chosen_candidate_id:
            review_store.void_decisions(connection, line_id, _SELECTION, actor.at)
        if decision_type in _AMOUNTS:
            review_store.void_decisions(connection, line_id, [decision_type], actor.at)
        if decision_type is DecisionType.EXCLUDE:
            review_store.close_exclusion_proposal(connection, line_id, actor.at)
        decision_id = review_store.add_decision(connection, decision)

        before = selected_candidate(state)
        after = selected_candidate(view_line(connection, stored, knowledge, terms).state)
        if (before and before.candidate_id) != (after and after.candidate_id):
            review_store.void_decisions(connection, line_id, _AMOUNTS, actor.at)

        resolved = refresh(
            connection,
            request_id,
            knowledge,
            terms,
            at=actor.at,
            user_id=actor.user_id,
            note=decision.justification,
        )
        decision = decision.model_copy(update={"resolves_exceptions": resolved})
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="line_decision",
            entity_id=decision_id,
            action=decision_type,
            after=decision.model_dump(
                mode="json", exclude={"contract", "version", "decided_by", "decided_at"}
            ),
        )
        return decision


def propose_exclusion(
    connection: sqlite3.Connection, line_id: int, actor: Actor, justification: str
) -> int:
    """Pide al aprobador que excluya la línea. No cambia nada hasta que decida."""
    with transaction(connection):
        require_role(connection, actor, CAN_PROPOSE_EXCLUSION)
        _line(connection, line_id)
        note = require_text(justification)
        decisions = review_store.load_decisions(connection, line_id)
        if any(decision.decision_type is DecisionType.EXCLUDE for decision in decisions):
            raise ServiceError("la línea ya está excluida")
        if review_store.open_exclusion_proposal(connection, line_id) is not None:
            raise ServiceError("ya hay una propuesta de exclusión pendiente para esta línea")
        proposal_id = review_store.add_exclusion_proposal(
            connection, line_id, note, user_id=actor.user_id, at=actor.at
        )
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="request_line",
            entity_id=line_id,
            action="PROPOSE_EXCLUSION",
            after={"reason": note},
        )
        return proposal_id


def decline_exclusion(
    connection: sqlite3.Connection, line_id: int, actor: Actor, reason: str
) -> None:
    """El aprobador mantiene la línea. Para aceptar la propuesta se registra un `EXCLUDE`."""
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE)
        note = require_text(reason)
        if review_store.open_exclusion_proposal(connection, line_id) is None:
            raise ServiceError("no hay una propuesta de exclusión pendiente")
        review_store.close_exclusion_proposal(connection, line_id, actor.at)
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="request_line",
            entity_id=line_id,
            action="DECLINE_EXCLUSION",
            after={"reason": note},
        )


def reopen_line(
    connection: sqlite3.Connection, line_id: int, terms: QuoteTerms, actor: Actor, reason: str
) -> None:
    """Reincorpora una línea excluida."""
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE)
        request_id, _ = _line(connection, line_id)
        review_store.void_decisions(connection, line_id, [DecisionType.EXCLUDE], actor.at)
        _finish(connection, request_id, terms, actor, reason, "request_line", line_id, "REOPEN")


def set_global_discount(
    connection: sqlite3.Connection,
    request_id: int,
    discount_bp: int,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Un descuento por encima del límite del rol se registra, pero bloquea hasta autorizarse."""
    if not 0 <= discount_bp <= 10_000:
        raise ServiceError("el descuento debe estar entre 0 % y 100 %")
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        discount_id = review_store.add_global_discount(
            connection,
            request_id=request_id,
            discount_bp=discount_bp,
            justification=require_text(reason),
            user_id=actor.user_id,
            at=actor.at,
        )
        _finish(
            connection,
            request_id,
            terms,
            actor,
            reason,
            "global_discount",
            discount_id,
            "SET_GLOBAL_DISCOUNT",
            after={"discount_bp": discount_bp},
        )


def resolve_requirement(
    connection: sqlite3.Connection,
    requirement_id: int,
    billing: Billing,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Responde por una condición que el catálogo no puede comprobar, por ejemplo NACE.

    `INCLUDED`: se confirma que se cumple. `CHARGED`: se cumple con un servicio que se cotiza
    en una línea nueva. `NOT_APPLICABLE`: no corresponde a estos productos.
    """
    if billing is Billing.UNDECIDED:
        raise ServiceError("falta indicar cómo se atiende el requisito")
    with transaction(connection):
        require_role(connection, actor, CAN_CONFIRM_REQUIREMENT)
        requirement = review_store.load_requirement(connection, requirement_id)
        if (
            requirement is None
            or requirement.nature is not RequirementNature.CONSTRAINT
            or requirement.attribute_code is not None
        ):
            raise ServiceError("ese requisito no admite una confirmación manual")
        if requirement.billing is not Billing.UNDECIDED:
            raise ServiceError("el requisito ya fue resuelto")
        review_store.set_billing(connection, requirement_id, billing)
        if billing is Billing.CHARGED:
            request_store.add_service_line(
                connection, requirement.request_id, requirement_id, requirement.description
            )
        _finish(
            connection,
            requirement.request_id,
            terms,
            actor,
            reason,
            "requirement",
            requirement_id,
            "RESOLVE_REQUIREMENT",
            before={"billing": Billing.UNDECIDED},
            after={"billing": billing},
        )


# Correcciones -----------------------------------------------------------------------------------


def correct_attribute(
    connection: sqlite3.Connection,
    line_id: int,
    code: AttributeCode,
    value: str,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Añade el valor confirmado por una persona y vuelve a comparar la línea.

    El valor original se conserva, y las decisiones tomadas con los datos anteriores caducan.
    """
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        request_id, stored = _line(connection, line_id)
        line = stored.line
        if line.line_type is not LineType.PRODUCT:
            raise ServiceError("un servicio no tiene atributos técnicos")
        knowledge = load_knowledge(connection)
        corrected = user_attribute(code, value, knowledge)
        if corrected is None:
            raise ServiceError(f"«{value}» no es un valor reconocido de {code}")
        before = next((a.norm_value for a in line.attributes if a.code is code), None)
        others = [attribute for attribute in line.attributes if attribute.code is not code]
        _reevaluate(
            connection, line, line.category_code, [*others, corrected], knowledge, terms, actor
        )
        _finish(
            connection,
            request_id,
            terms,
            actor,
            reason,
            "request_line",
            line_id,
            "CORRECT_ATTRIBUTE",
            before={"attribute_code": code, "norm_value": before},
            after={"attribute_code": code, "norm_value": corrected.norm_value},
        )


def correct_category(
    connection: sqlite3.Connection,
    line_id: int,
    category: Category,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Cambia la familia de un producto y vuelve a compararlo."""
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        request_id, stored = _line(connection, line_id)
        line = stored.line
        if line.line_type is not LineType.PRODUCT:
            raise ServiceError("un servicio no tiene familia")
        knowledge = load_knowledge(connection)
        request_store.update_line(connection, line_id, category, line.quantity_e3, line.uom)
        _reevaluate(connection, line, category, line.attributes, knowledge, terms, actor)
        _finish(
            connection,
            request_id,
            terms,
            actor,
            reason,
            "request_line",
            line_id,
            "CORRECT_CATEGORY",
            before={"category_code": line.category_code},
            after={"category_code": category},
        )


def correct_quantity(
    connection: sqlite3.Connection,
    line_id: int,
    quantity_e3: int,
    uom: Uom,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Cambia cantidad y unidad. El texto del cliente se conserva en `quantity_raw` y `uom_raw`.

    No altera el dictamen. Un precio manual sí caduca si cambia la unidad a la que se refería.
    """
    if quantity_e3 <= 0:
        raise ServiceError("la cantidad debe ser mayor que cero")
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        request_id, stored = _line(connection, line_id)
        line = stored.line
        request_store.update_line(connection, line_id, line.category_code, quantity_e3, uom)
        if uom is not line.uom:
            review_store.void_decisions(connection, line_id, [DecisionType.SET_PRICE], actor.at)
        _finish(
            connection,
            request_id,
            terms,
            actor,
            reason,
            "request_line",
            line_id,
            "CORRECT_QUANTITY",
            before={"quantity_e3": line.quantity_e3, "uom": line.uom},
            after={"quantity_e3": quantity_e3, "uom": uom},
        )


def reevaluate_line(
    connection: sqlite3.Connection, line_id: int, terms: QuoteTerms, actor: Actor, reason: str
) -> None:
    """Vuelve a buscar y comparar, por ejemplo tras dar de alta un producto."""
    with transaction(connection):
        require_role(connection, actor, frozenset(Role))
        request_id, stored = _line(connection, line_id)
        line = stored.line
        knowledge = load_knowledge(connection)
        _reevaluate(connection, line, line.category_code, line.attributes, knowledge, terms, actor)
        _finish(connection, request_id, terms, actor, reason, "request_line", line_id, "REEVALUATE")


def recompare_lines(
    connection: sqlite3.Connection,
    line_ids: Sequence[int],
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
) -> None:
    """Vuelve a comparar varias líneas al cambiar el conocimiento técnico. No abre transacción."""
    knowledge = load_knowledge(connection)
    for line_id in line_ids:
        request_id, stored = _line(connection, line_id)
        line = stored.line
        _reevaluate(connection, line, line.category_code, line.attributes, knowledge, terms, actor)
        _finish(connection, request_id, terms, actor, reason, "request_line", line_id, "REEVALUATE")


# Piezas internas --------------------------------------------------------------------------------


def _line(connection: sqlite3.Connection, line_id: int) -> tuple[int, request_store.StoredLine]:
    found = request_store.load_line(connection, line_id)
    if found is None:
        raise ServiceError("la línea no existe")
    return found


def _reevaluate(
    connection: sqlite3.Connection,
    line: NormalizedLine,
    category: Category | None,
    attributes: list[NormalizedAttribute],
    knowledge: Knowledge,
    terms: QuoteTerms,
    actor: Actor,
) -> None:
    line_id = line.line_id
    request_store.sync_attributes(connection, line_id, reinterpret(category, attributes, knowledge))
    review_store.void_decisions(connection, line_id, DecisionType, actor.at)
    _, stored = _line(connection, line_id)
    evaluate_line(connection, stored.line, knowledge, terms, actor.at)


def _finish(
    connection: sqlite3.Connection,
    request_id: int,
    terms: QuoteTerms,
    actor: Actor,
    reason: str,
    entity: str,
    entity_id: int,
    action: str,
    before: dict[str, JsonValue] | None = None,
    after: dict[str, JsonValue] | None = None,
) -> None:
    """Actualiza las excepciones y deja constancia, siempre con motivo."""
    note = require_text(reason)
    refresh(
        connection,
        request_id,
        load_knowledge(connection),
        terms,
        at=actor.at,
        user_id=actor.user_id,
        note=note,
    )
    review_store.add_audit_event(
        connection,
        at=actor.at,
        user_id=actor.user_id,
        entity=entity,
        entity_id=entity_id,
        action=action,
        before=before,
        after={**(after or {}), "reason": note},
    )
