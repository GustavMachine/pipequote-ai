"""Registro de llamadas al modelo. Ninguna función confirma la transacción."""

import sqlite3
from datetime import datetime, timedelta

from pipequote.contracts.enums import LlmMode, LlmOutcome
from pipequote.infrastructure.db.connection import insert
from pipequote.infrastructure.db.request_store import timestamp
from pipequote.infrastructure.llm import ModelReply


def add_call(
    connection: sqlite3.Connection,
    *,
    request_id: int,
    mode: LlmMode,
    model: str,
    prompt_version: str,
    input_hash: str,
    outcome: LlmOutcome,
    reply: ModelReply | None,
    cost_usd_e6: int | None,
    at: datetime,
) -> int:
    """`reply` nulo: la llamada no obtuvo respuesta."""
    usage = reply.usage if reply else None
    recorded_at = reply.recorded_at if reply else None
    return insert(
        connection,
        "llm_call",
        request_id=request_id,
        mode=mode,
        model=model,
        prompt_version=prompt_version,
        schema_version="1.0",
        input_hash=input_hash,
        input_tokens=usage.input_tokens if usage else None,
        cached_tokens=usage.cached_tokens if usage else None,
        cache_write_tokens=usage.cache_write_tokens if usage else None,
        output_tokens=usage.output_tokens if usage else None,
        reasoning_tokens=usage.reasoning_tokens if usage else None,
        cost_usd_e6=cost_usd_e6,
        latency_ms=reply.latency_ms if reply else None,
        outcome=outcome,
        called_at=timestamp(at),
        response_text=reply.text if reply else None,
        recorded_at=timestamp(recorded_at) if recorded_at else None,
    )


def find_response(connection: sqlite3.Connection, input_hash: str, model: str) -> str | None:
    """Respuesta ya pagada a la misma entrada, si el modelo terminó de responder."""
    row = connection.execute(
        """
        SELECT response_text FROM llm_call
        WHERE input_hash = ? AND model = ? AND mode = 'LIVE' AND response_text IS NOT NULL
        ORDER BY llm_call_id DESC LIMIT 1
        """,
        (input_hash, model),
    ).fetchone()
    return row["response_text"] if row else None


def spent_last_day_e6(connection: sqlite3.Connection, at: datetime) -> int:
    (total,) = connection.execute(
        "SELECT coalesce(sum(cost_usd_e6), 0) FROM llm_call WHERE mode = 'LIVE' AND called_at > ?",
        (timestamp(at - timedelta(days=1)),),
    ).fetchone()
    return int(total)
