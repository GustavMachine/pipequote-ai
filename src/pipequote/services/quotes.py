"""Preparación, aprobación y documentos de una cotización (M08 y M09)."""

import sqlite3
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from pipequote.contracts.enums import (
    CheckResult,
    DecisionType,
    LineType,
    PriceOrigin,
    QuoteLineStatus,
    QuoteStatus,
    RequestStatus,
)
from pipequote.domain.display import show_value
from pipequote.domain.exceptions import CATALOG
from pipequote.domain.pricing import (
    NotQuotedInput,
    QuotedInput,
    QuoteHeader,
    calculate_quote,
    select_tax_rate,
)
from pipequote.domain.review import CAN_APPROVE, CAN_SET_AMOUNTS, selected_candidate
from pipequote.infrastructure.db import quote_store, request_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.db.quote_store import LineSource, StoredQuote
from pipequote.infrastructure.rendering.pdf import render_pdf
from pipequote.infrastructure.rendering.xlsx import render_xlsx
from pipequote.services.common import (
    LIMA,
    Actor,
    QuoteTerms,
    ServiceError,
    require_role,
    require_text,
)
from pipequote.services.evaluation import (
    LINE_CODES,
    LineView,
    global_findings,
    refresh,
    view_request,
)

_SELECTION = (DecisionType.SELECT_PRODUCT, DecisionType.ACCEPT_SUBSTITUTE)


@dataclass(frozen=True)
class Approval:
    """`warnings` no impide aprobar, pero queda en la auditoría."""

    quote: StoredQuote
    warnings: list[str]


@dataclass(frozen=True)
class _Draft:
    quote: StoredQuote
    tax_rate_id: int
    sources: dict[int, LineSource]
    blockers: list[str]


def prepare_quote(
    connection: sqlite3.Connection, request_id: int, terms: QuoteTerms, actor: Actor
) -> StoredQuote:
    """Calcula la cotización con lo decidido hasta ahora.

    Con bloqueos queda en borrador y las líneas afectadas figuran como no cotizadas. Sin ellos
    queda pendiente de aprobar. Solo después de una aprobación se crea una versión nueva.
    """
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        refresh(
            connection,
            request_id,
            load_knowledge(connection),
            terms,
            at=actor.at,
            user_id=actor.user_id,
            note="la condición ya no se cumple",
        )
        draft = _build(connection, request_id, terms)
        is_open = draft.quote.quote_id > 0
        quote_id = quote_store.save_quote(
            connection,
            request_id=request_id,
            status=draft.quote.status,
            quote=draft.quote.priced,
            tax_rate_id=draft.tax_rate_id,
            sources=draft.sources,
            replaces=draft.quote.quote_id if is_open else None,
        )
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="quote",
            entity_id=quote_id,
            action="PREPARE",
            after={"status": draft.quote.status, "total_minor": draft.quote.priced.total_minor},
        )
        return replace(draft.quote, quote_id=quote_id)


def approve_quote(connection: sqlite3.Connection, quote_id: int, actor: Actor) -> Approval:
    """Vuelve a calcular con los datos actuales y, si nada cambió, congela la versión."""
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE)
        stored = _load(connection, quote_id)
        if stored.status is not QuoteStatus.PENDING_APPROVAL:
            raise ServiceError(f"solo se aprueba una cotización pendiente; está en {stored.status}")
        priced = stored.priced
        if priced.customer_name is None:
            raise ServiceError("falta identificar al cliente")
        if not priced.issue_date <= actor.at.astimezone(LIMA).date() <= priced.valid_until:
            raise ServiceError("la fecha de aprobación está fuera de la vigencia de la oferta")

        validity_days = (priced.valid_until - priced.issue_date).days
        terms = QuoteTerms(priced.issue_date, priced.currency, validity_days)
        current = _build(connection, stored.request_id, terms)
        if current.blockers:
            raise ServiceError("quedan bloqueos por resolver: " + "; ".join(current.blockers))
        if current.quote.priced != priced:
            raise ServiceError("los datos cambiaron; hay que volver a preparar la cotización")

        warnings = _approval_warnings(connection, stored, actor)
        quote_store.approve(connection, stored, user_id=actor.user_id, at=actor.at)
        request_store.set_request_status(connection, stored.request_id, RequestStatus.QUOTED)
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="quote",
            entity_id=quote_id,
            action="APPROVE",
            before={"status": stored.status},
            after={
                "status": QuoteStatus.APPROVED,
                "payload_sha256": quote_store.fingerprint(priced),
                "warnings": [*warnings],
            },
        )
        return Approval(_load(connection, quote_id), warnings)


def reject_quote(connection: sqlite3.Connection, quote_id: int, actor: Actor, reason: str) -> None:
    with transaction(connection):
        require_role(connection, actor, CAN_APPROVE)
        note = require_text(reason)
        stored = _load(connection, quote_id)
        if stored.status is not QuoteStatus.PENDING_APPROVAL:
            raise ServiceError(f"solo se rechaza una cotización pendiente; está en {stored.status}")
        quote_store.set_quote_status(connection, quote_id, QuoteStatus.REJECTED)
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="quote",
            entity_id=quote_id,
            action="REJECT",
            before={"status": stored.status},
            after={"status": QuoteStatus.REJECTED, "reason": note},
        )


def export_quote(
    connection: sqlite3.Connection, quote_id: int, directory: Path
) -> tuple[Path, Path]:
    """Escribe el XLSX y el PDF. El sistema no los envía: los descarga y envía una persona."""
    directory.mkdir(parents=True, exist_ok=True)
    name, xlsx, pdf = render_quote(connection, quote_id)
    paths = directory / f"{name}.xlsx", directory / f"{name}.pdf"
    paths[0].write_bytes(xlsx)
    paths[1].write_bytes(pdf)
    return paths


def render_quote(connection: sqlite3.Connection, quote_id: int) -> tuple[str, bytes, bytes]:
    """Nombre sin extensión, XLSX y PDF. Lo que no es una oferta vigente lleva una marca."""
    stored = _load(connection, quote_id)
    mark = {
        QuoteStatus.APPROVED: None,
        QuoteStatus.SUPERSEDED: "VERSIÓN REEMPLAZADA – NO VIGENTE",
    }.get(stored.status, "BORRADOR – NO VÁLIDO COMO OFERTA")
    suffix = "" if mark is None else "-" + mark.split(" – ")[0].replace(" ", "-")
    name = f"{stored.priced.quote_number}-v{stored.priced.quote_version}{suffix}"
    return name, render_xlsx(stored.priced, mark), render_pdf(stored.priced, mark)


# Construcción -----------------------------------------------------------------------------------


def _load(connection: sqlite3.Connection, quote_id: int) -> StoredQuote:
    stored = quote_store.load_quote(connection, quote_id)
    if stored is None:
        raise ServiceError("la cotización no existe")
    return stored


def _build(connection: sqlite3.Connection, request_id: int, terms: QuoteTerms) -> _Draft:
    """Cotización que corresponde al estado actual. No escribe nada.

    Reutiliza número y versión mientras no haya una aprobación. Un `quote_id` 0 indica que la
    versión todavía no existe.
    """
    request = request_store.load_request(connection, request_id)
    if request is None:
        raise ServiceError("la solicitud no existe")
    latest = quote_store.latest_quote_id(connection, request_id)
    previous = _load(connection, latest) if latest is not None else None
    is_frozen = previous is not None and previous.status in {
        QuoteStatus.APPROVED,
        QuoteStatus.SUPERSEDED,
    }
    if previous is None:
        prefix = "DEMO" if request.is_synthetic else "COT"
        number = quote_store.next_quote_number(connection, f"{prefix}-{terms.issue_date.year}-")
        version = 1
    else:
        number = previous.priced.quote_number
        version = previous.priced.quote_version + int(is_frozen)

    views = view_request(connection, request_id, load_knowledge(connection), terms)
    blockers = [
        f"línea {view.line_no}, {finding.label}"
        for view in views
        for finding in view.findings
        if finding.is_blocking
    ]
    blockers += [f.label for f in global_findings(connection, request_id) if f.is_blocking]
    # Lo que señaló la extracción no se deduce de las líneas: solo consta como excepción abierta.
    blockers += [
        CATALOG[case.code].label
        for case in review_store.open_exceptions(connection, request_id)
        if case.code not in LINE_CODES and CATALOG[case.code].is_blocking
    ]
    inputs = [_line_input(connection, view) for view in views]
    discount = review_store.load_global_discount(connection, request_id)
    rates = quote_store.load_tax_rates(connection)
    try:
        rate = select_tax_rate(rates, terms.issue_date)
    except ValueError as error:
        raise ServiceError(str(error)) from error
    priced = calculate_quote(
        QuoteHeader(
            quote_number=number,
            quote_version=version,
            customer_name=request.customer_name,
            currency=terms.currency,
            issue_date=terms.issue_date,
            valid_until=terms.issue_date + timedelta(days=terms.validity_days),
            global_discount_bp=discount.discount_bp if discount else 0,
            is_synthetic=request.is_synthetic,
            issuer=quote_store.load_issuer(connection),
        ),
        inputs,
        rate,
    )
    if not blockers and all(line.status is QuoteLineStatus.NOT_QUOTED for line in priced.lines):
        raise ServiceError("no queda ninguna línea por cotizar")
    return _Draft(
        quote=StoredQuote(
            quote_id=previous.quote_id if previous is not None and not is_frozen else 0,
            request_id=request_id,
            status=QuoteStatus.DRAFT if blockers else QuoteStatus.PENDING_APPROVAL,
            priced=priced,
        ),
        tax_rate_id=rate.tax_rate_id,
        sources={view.state.line.line_id: _source(view) for view in views},
        blockers=blockers,
    )


def _source(view: LineView) -> LineSource:
    if excluded := view.decision(DecisionType.EXCLUDE):
        return LineSource(excluded.decision_id, None)
    decision = view.decision(*_SELECTION) or view.decision(DecisionType.SET_PRICE)
    product = selected_candidate(view.state)
    return LineSource(
        decision.decision_id if decision else None, product.candidate_id if product else None
    )


def _line_input(connection: sqlite3.Connection, view: LineView) -> QuotedInput | NotQuotedInput:
    state, line = view.state, view.state.line
    excluded = view.decision(DecisionType.EXCLUDE)
    blocking = [finding.label for finding in view.findings if finding.is_blocking]
    if excluded is not None or blocking:
        return NotQuotedInput(
            line_id=line.line_id,
            line_no=view.line_no,
            description=line.description_raw,
            quantity_e3=line.quantity_e3,
            uom=line.uom,
            note=excluded.justification if excluded else "Pendiente: " + ", ".join(blocking),
            customer_description=line.description_raw,
        )

    product = selected_candidate(state)
    price = state.manual_price_e4 or (product.price.unit_price_e4 if product else None)
    if (
        line.quantity_e3 is None
        or line.uom is None
        or price is None
        or (product is None and line.line_type is LineType.PRODUCT)
    ):
        raise AssertionError("una línea sin bloqueos debe tener producto, cantidad y precio")
    notes = []
    accepted = view.decision(DecisionType.ACCEPT_SUBSTITUTE)
    if accepted is not None and accepted.candidate_id is not None:
        notes.append(_substitution_note(connection, accepted.candidate_id))
    notes += [f"{f.label[0].upper()}{f.label[1:]}" for f in view.findings]
    return QuotedInput(
        line_id=line.line_id,
        line_no=view.line_no,
        description=product.description if product else line.description_raw,
        quantity_e3=line.quantity_e3,
        uom=line.uom,
        unit_price_e4=price,
        price_origin=PriceOrigin.MANUAL if state.manual_price_e4 else PriceOrigin.PRICE_LIST,
        discount_bp=state.discount_bp,
        note=". ".join(notes) or None,
        customer_description=line.description_raw,
    )


def _substitution_note(connection: sqlite3.Connection, candidate_id: int) -> str:
    """El cliente debe ver en qué difiere lo ofrecido de lo que pidió."""
    parts = []
    for check in quote_store.load_checks(connection, candidate_id):
        offered = show_value(check.offered) if check.offered else "por confirmar"
        if check.result is not CheckResult.MATCH:
            requested = show_value(check.requested) if check.requested else f"«{check.raw_value}»"
            parts.append(f"{check.attribute_name}: pedido {requested}, ofrecido {offered}")
        elif check.is_inferred:
            parts.append(
                f"{check.attribute_name}: se interpretó «{check.raw_value}» como {offered}"
            )
    return "Alternativa aceptada: " + "; ".join(parts)


def _approval_warnings(
    connection: sqlite3.Connection, quote: StoredQuote, actor: Actor
) -> list[str]:
    """Quien fija importes no debería aprobar la misma cotización. No se impide: se registra."""
    authors = {
        decision.decided_by
        for line in quote.priced.lines
        for decision in review_store.load_decisions(connection, line.line_id)
        if decision.decision_type in {DecisionType.SET_PRICE, DecisionType.SET_DISCOUNT}
    }
    if discount := review_store.load_global_discount(connection, quote.request_id):
        authors.add(discount.decided_by)
    if actor.user_id in authors:
        return ["quien aprueba también fijó precios o descuentos de esta cotización"]
    return []
