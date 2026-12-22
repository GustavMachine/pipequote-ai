"""Interpreta una solicitud con el modelo de IA y comprueba su respuesta (M03).

El modelo solo transcribe. Aquí se decide si se le pregunta, cuánto se gasta, qué se acepta y qué
pasa a una persona. Cada llamada queda registrada aunque después falle todo lo demás.
"""

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from pipequote.contracts import ExtractionResult
from pipequote.contracts.enums import ExceptionCode, LlmMode, LlmOutcome, RequestStatus
from pipequote.domain.exceptions import Finding
from pipequote.domain.extraction_check import CheckedExtraction, check_extraction
from pipequote.domain.rules_reader import read_with_rules
from pipequote.infrastructure.db import llm_store, request_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.llm import (
    ExtractionInput,
    Extractor,
    LlmSettings,
    ModelReply,
    ModelUnavailableError,
    build_input,
)
from pipequote.infrastructure.llm.prompt import PROMPT_VERSION
from pipequote.services.common import QuoteTerms, ServiceError
from pipequote.services.review import process_extraction, require_interpretable

READ_WITHOUT_AI = "READ_WITHOUT_AI"
"""Acción de la auditoría que deja constancia de que no intervino ningún modelo."""


class ExtractionUnavailableError(ServiceError):
    """No se pudo preguntar al modelo. La solicitud no cambia: se reintenta o se captura a mano."""


@dataclass(frozen=True)
class ExtractionOutcome:
    """`is_interpreted` falso: ninguna respuesta sirvió y corresponde la captura manual."""

    is_interpreted: bool
    issue_count: int


@dataclass(frozen=True)
class _Attempt:
    model: str
    checked: CheckedExtraction | None


def _fewest_issues(attempts: Sequence[_Attempt]) -> CheckedExtraction | None:
    usable = [attempt.checked for attempt in attempts if attempt.checked is not None]
    return min(usable, key=lambda checked: len(checked.issues), default=None)


def extract_request(
    connection: sqlite3.Connection,
    request_id: int,
    extractor: Extractor,
    settings: LlmSettings,
    terms: QuoteTerms,
    *,
    at: datetime,
) -> ExtractionOutcome:
    """Pregunta al modelo base y, si algo no se puede comprobar, una sola vez al mayor."""
    require_interpretable(connection, request_id)
    blocks = request_store.load_blocks(connection, request_id)
    request = build_input(blocks)
    if request.size > settings.max_input_chars:
        raise ExtractionUnavailableError(
            "la solicitud es demasiado grande para interpretarla de una vez: "
            "hay que dividirla o capturarla a mano"
        )
    asker = _Asker(connection, request_id, extractor, settings, request, at)
    texts = {block.block_id: block.text for block in blocks}

    attempts = [asker.ask(settings.base_model, texts)]
    first = attempts[0].checked
    if extractor.mode is LlmMode.LIVE and (first is None or not first.is_clean):
        try:
            attempts.append(asker.ask(settings.escalation_model, texts))
        except ExtractionUnavailableError:
            # Sin el segundo modelo aún sirve lo comprobado del primero. Si no hay nada, se
            # informa: un corte de red no debe cerrar la puerta a reintentar.
            if first is None:
                raise

    return _process(connection, request_id, _fewest_issues(attempts), terms, at)


def read_without_ai(
    connection: sqlite3.Connection, request_id: int, terms: QuoteTerms, *, at: datetime
) -> ExtractionOutcome:
    """Lee tablas y listas con reglas, en este equipo. Pasa por las mismas comprobaciones."""
    require_interpretable(connection, request_id)
    texts = {
        block.block_id: block.text for block in request_store.load_blocks(connection, request_id)
    }
    checked = check_extraction(read_with_rules(texts, load_knowledge(connection)), texts)
    with transaction(connection):
        review_store.add_audit_event(
            connection,
            at=at,
            user_id=None,
            entity="request",
            entity_id=request_id,
            action=READ_WITHOUT_AI,
        )
    return _process(connection, request_id, checked, terms, at)


def _process(
    connection: sqlite3.Connection,
    request_id: int,
    best: CheckedExtraction | None,
    terms: QuoteTerms,
    at: datetime,
) -> ExtractionOutcome:
    if best is None or not best.payload.items:
        _give_up(connection, request_id, at)
        return ExtractionOutcome(is_interpreted=False, issue_count=1)
    extraction = ExtractionResult(
        request_id=request_id,
        items=best.payload.items,
        requirements=best.payload.requirements,
        unparsed_fragments=best.payload.unparsed_fragments,
    )
    process_extraction(connection, extraction, terms, at=at, issues=best.issues)
    return ExtractionOutcome(is_interpreted=True, issue_count=len(best.issues))


@dataclass(frozen=True)
class _Asker:
    connection: sqlite3.Connection
    request_id: int
    extractor: Extractor
    settings: LlmSettings
    request: ExtractionInput
    at: datetime

    def ask(self, model: str, texts: Mapping[str, str]) -> _Attempt:
        is_live = self.extractor.mode is LlmMode.LIVE
        if is_live:
            previous = llm_store.find_response(self.connection, self.request.full_hash, model)
            if previous is not None:
                return _Attempt(model, read_reply(self.request, previous, texts))
            self._require_budget(model)
        try:
            reply = self.extractor.extract(self.request, model)
        except ModelUnavailableError as error:
            if is_live:
                self._record(model, None, LlmOutcome.API_ERROR)
            raise ExtractionUnavailableError(str(error)) from error
        checked = read_reply(self.request, reply.text, texts)
        self._record(reply.model, reply, outcome_of(checked))
        return _Attempt(reply.model, checked)

    def _require_budget(self, model: str) -> None:
        spent = llm_store.spent_last_day_e6(self.connection, self.at)
        worst = self.settings.worst_case_e6(model, self.request.size)
        if spent + worst > self.settings.daily_budget_e6:
            raise ExtractionUnavailableError(
                f"la llamada podría superar el límite diario de USD "
                f"{self.settings.daily_budget_e6 / 1_000_000:.2f}: "
                f"ya se gastaron USD {spent / 1_000_000:.4f}"
            )

    def _record(self, model: str, reply: ModelReply | None, outcome: LlmOutcome) -> None:
        cost = None
        if self.extractor.mode is LlmMode.LIVE and reply is not None:
            cost = reply_cost_e6(self.settings, reply)
        with transaction(self.connection):
            llm_store.add_call(
                self.connection,
                request_id=self.request_id,
                mode=self.extractor.mode,
                model=model,
                prompt_version=PROMPT_VERSION,
                input_hash=self.request.full_hash,
                outcome=outcome,
                reply=reply,
                cost_usd_e6=cost,
                at=self.at,
            )


def read_reply(
    request: ExtractionInput, text: str | None, texts: Mapping[str, str]
) -> CheckedExtraction | None:
    """`None` si la respuesta falta o no cumple el contrato."""
    if text is None:
        return None
    try:
        return check_extraction(request.parse(text), texts)
    except ValidationError:
        return None


def outcome_of(checked: CheckedExtraction | None) -> LlmOutcome:
    if checked is None:
        return LlmOutcome.SCHEMA_ERROR
    has_bad_evidence = any(i.code is ExceptionCode.EVIDENCE_NOT_FOUND for i in checked.issues)
    return LlmOutcome.EVIDENCE_ERROR if has_bad_evidence else LlmOutcome.OK


def reply_cost_e6(settings: LlmSettings, reply: ModelReply) -> int | None:
    if reply.usage is None:
        return None
    return settings.cost_e6(
        reply.model,
        input_tokens=reply.usage.input_tokens,
        cached_tokens=reply.usage.cached_tokens,
        cache_write_tokens=reply.usage.cache_write_tokens,
        output_tokens=reply.usage.output_tokens,
    )


def _give_up(connection: sqlite3.Connection, request_id: int, at: datetime) -> None:
    """Deja la solicitud lista para la captura manual."""
    with transaction(connection):
        review_store.open_exception(
            connection, request_id, None, Finding(ExceptionCode.EXTRACTION_INVALID), at
        )
        request_store.set_request_status(connection, request_id, RequestStatus.MANUAL_ENTRY)
        review_store.add_audit_event(
            connection,
            at=at,
            user_id=None,
            entity="request",
            entity_id=request_id,
            action="EXTRACTION_FAILED",
        )
