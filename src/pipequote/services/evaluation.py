"""Evalúa las líneas contra el catálogo y mantiene al día sus excepciones.

Ninguna función abre transacción: las usan los casos de uso de los otros módulos.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from pipequote.contracts import CandidateSet
from pipequote.contracts.enums import (
    AttributeCode,
    DecisionType,
    ExceptionCode,
    LineType,
    QuoteStatus,
    RequestStatus,
)
from pipequote.contracts.matching import AttributeConflict, NormalizedLine
from pipequote.domain.compatibility import evaluate
from pipequote.domain.exceptions import Finding
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import find_missing
from pipequote.domain.review import CandidateState, LineState, assess_discount, assess_line
from pipequote.infrastructure.db import quote_store, request_store, review_store
from pipequote.infrastructure.db.catalog import find_candidates
from pipequote.services.common import QuoteTerms, ServiceError

# Muy por encima de los candidatos de una familia y un diámetro; si se supera, el motor se niega.
_SEARCH_LIMIT = 500

# Excepciones que se deducen aquí. Las de lectura de documentos las abre y cierra otro módulo.
LINE_CODES = frozenset(
    {
        ExceptionCode.SOURCE_CONFLICT,
        ExceptionCode.MISSING_ATTRIBUTE,
        ExceptionCode.NO_CANDIDATE,
        ExceptionCode.MULTIPLE_EXACT,
        ExceptionCode.TECHNICAL_REVIEW,
        ExceptionCode.REQUIREMENT_UNMET,
        ExceptionCode.UOM_MISMATCH,
        ExceptionCode.NO_PRICE,
        ExceptionCode.PRICE_EXPIRED,
        ExceptionCode.CURRENCY_MISMATCH,
        ExceptionCode.DISCOUNT_OVER_LIMIT,
        ExceptionCode.STOCK_UNKNOWN,
        ExceptionCode.STOCK_INSUFFICIENT,
    }
)


@dataclass(frozen=True)
class LineView:
    """Estado de una línea junto con las decisiones que lo explican."""

    line_no: int
    state: LineState
    decisions: list[review_store.DecisionRow]
    findings: list[Finding]

    def decision(self, *types: DecisionType) -> review_store.DecisionRow | None:
        """La más reciente de esos tipos, si tiene efecto."""
        return next((d for d in reversed(self.decisions) if d.decision_type in types), None)


def search(
    connection: sqlite3.Connection, line: NormalizedLine, terms: QuoteTerms
) -> CandidateSet | None:
    size = next((a.norm_value for a in line.attributes if a.code is AttributeCode.NPS), None)
    if line.line_type is not LineType.PRODUCT or line.category_code is None or size is None:
        return None
    return find_candidates(
        connection,
        line_id=line.line_id,
        category=line.category_code,
        size=size,
        on_date=terms.issue_date,
        currency=terms.currency,
        limit=_SEARCH_LIMIT,
    )


def evaluate_line(
    connection: sqlite3.Connection,
    line: NormalizedLine,
    knowledge: Knowledge,
    terms: QuoteTerms,
    at: datetime,
) -> None:
    """Sustituye los dictámenes vigentes de la línea por los de una comparación nueva."""
    request_store.retire_candidates(connection, line.line_id)
    if found := search(connection, line, terms):
        request_store.save_report(connection, evaluate(line, found, knowledge), at)


def view_line(
    connection: sqlite3.Connection,
    stored: request_store.StoredLine,
    knowledge: Knowledge,
    terms: QuoteTerms,
) -> LineView:
    line = stored.line
    decisions = review_store.load_decisions(connection, line.line_id)
    view = LineView(stored.line_no, LineState(line), decisions, [])
    chosen = view.decision(DecisionType.SELECT_PRODUCT, DecisionType.ACCEPT_SUBSTITUTE)
    price = view.decision(DecisionType.SET_PRICE)
    discount = view.decision(DecisionType.SET_DISCOUNT)
    conflicts = _open_conflicts(connection, line)
    state = LineState(
        line=line,
        candidates=_candidate_states(connection, line, decisions, terms),
        missing=find_missing(
            line.category_code, line.attributes, {c.attribute_code for c in conflicts}, knowledge
        ),
        conflicts=conflicts,
        unmet_requirements=review_store.unmet_requirements(connection, line.line_id),
        chosen_candidate_id=chosen.candidate_id if chosen else None,
        manual_price_e4=price.unit_price_e4 if price else None,
        discount_bp=(discount.discount_bp or 0) if discount else 0,
        discount_limit_bp=discount.max_line_bp if discount else 0,
        is_excluded=view.decision(DecisionType.EXCLUDE) is not None,
    )
    return LineView(stored.line_no, state, decisions, assess_line(state, terms.currency))


def _open_conflicts(
    connection: sqlite3.Connection, line: NormalizedLine
) -> list[AttributeConflict]:
    settled = {a.code for a in line.attributes if a.norm_value is not None}
    return [
        conflict
        for conflict in review_store.load_conflicts(connection, line.line_id)
        if conflict.attribute_code not in settled
    ]


def _candidate_states(
    connection: sqlite3.Connection,
    line: NormalizedLine,
    decisions: list[review_store.DecisionRow],
    terms: QuoteTerms,
) -> list[CandidateState]:
    """Dictámenes guardados con precio y existencia actuales.

    Un producto retirado del catálogo deja de aparecer, aunque conserve su dictamen.
    """
    found = search(connection, line, terms)
    products = {candidate.product_id: candidate for candidate in found.candidates} if found else {}
    rejected = {
        d.candidate_id for d in decisions if d.decision_type is DecisionType.REJECT_CANDIDATE
    }
    return [
        CandidateState(
            candidate_id=row.candidate_id,
            product_id=row.product_id,
            verdict=row.verdict,
            is_rejected=row.candidate_id in rejected,
            description=product.description,
            uom=product.uom,
            price=product.price,
            stock=product.stock,
        )
        for row in request_store.load_candidates(connection, line.line_id)
        if (product := products.get(row.product_id)) is not None
    ]


def view_request(
    connection: sqlite3.Connection, request_id: int, knowledge: Knowledge, terms: QuoteTerms
) -> list[LineView]:
    lines = request_store.load_lines(connection, request_id)
    if not lines:
        raise ServiceError("la solicitud no existe o no tiene líneas")
    return [view_line(connection, stored, knowledge, terms) for stored in lines]


def refresh(
    connection: sqlite3.Connection,
    request_id: int,
    knowledge: Knowledge,
    terms: QuoteTerms,
    *,
    at: datetime,
    user_id: int | None,
    note: str,
) -> list[int]:
    """Abre y cierra excepciones según el estado actual. Devuelve las que quedaron resueltas.

    Una cotización pendiente de aprobar vuelve a borrador: ya no refleja lo decidido.
    """
    resolved = []
    for view in view_request(connection, request_id, knowledge, terms):
        resolved += review_store.sync_exceptions(
            connection,
            request_id=request_id,
            line_id=view.state.line.line_id,
            findings=view.findings,
            managed=LINE_CODES,
            at=at,
            user_id=user_id,
            note=note,
        )
    resolved += review_store.sync_exceptions(
        connection,
        request_id=request_id,
        line_id=None,
        findings=global_findings(connection, request_id),
        managed=LINE_CODES,
        at=at,
        user_id=user_id,
        note=note,
    )
    is_blocked = bool(review_store.open_blocking_codes(connection, request_id))
    request_store.set_request_status(
        connection, request_id, RequestStatus.IN_REVIEW if is_blocked else RequestStatus.READY
    )
    latest = quote_store.latest_quote_id(connection, request_id)
    quote = quote_store.load_quote(connection, latest) if latest else None
    if quote is not None and quote.status is QuoteStatus.PENDING_APPROVAL:
        quote_store.set_quote_status(connection, quote.quote_id, QuoteStatus.DRAFT)
    return resolved


def global_findings(connection: sqlite3.Connection, request_id: int) -> list[Finding]:
    discount = review_store.load_global_discount(connection, request_id)
    return assess_discount(discount.discount_bp, discount.max_global_bp) if discount else []
