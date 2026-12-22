"""Adaptador de la API de OpenAI. Es el único módulo que envía datos fuera del equipo."""

import os
import time
from typing import Any

import openai

from pipequote.contracts.enums import LlmMode
from pipequote.infrastructure.llm.config import LlmSettings
from pipequote.infrastructure.llm.extractor import ModelReply, ModelUnavailableError, Usage
from pipequote.infrastructure.llm.prompt import ExtractionInput

KEY_VARIABLE = "PIPEQUOTE_OPENAI_API_KEY"
"""Propia del proyecto: así no se gasta por descuido la clave de otro."""


class OpenAiExtractor:
    """Una llamada por extracción, sin herramientas: el modelo no puede actuar sobre nada."""

    mode = LlmMode.LIVE

    def __init__(self, settings: LlmSettings, client: openai.OpenAI | None = None) -> None:
        self._settings = settings
        if client is None:
            key = os.environ.get(KEY_VARIABLE, "").strip()
            if not key:
                raise ModelUnavailableError(f"falta la variable {KEY_VARIABLE}")
            client = openai.OpenAI(api_key=key, timeout=settings.timeout_seconds, max_retries=2)
        self._client = client

    def extract(self, request: ExtractionInput, model: str) -> ModelReply:
        # El SDK exige tipos propios para unos diccionarios que ya valida la API.
        options: Any = {
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "extraction",
                    "schema": dict(request.schema),
                    "strict": True,
                }
            }
        }
        if model.startswith(("gpt-5", "gpt-6")):
            options["reasoning"] = {"effort": self._settings.reasoning_effort}
        start = time.monotonic()
        try:
            response = self._client.responses.create(
                model=model,
                instructions=request.instructions,
                input=request.content,
                max_output_tokens=self._settings.max_output_tokens,
                store=False,
                **options,
            )
        except openai.OpenAIError as error:
            raise ModelUnavailableError(_explain(error)) from error
        latency_ms = round((time.monotonic() - start) * 1000)
        return ModelReply(
            model=model,
            text=(response.output_text or None) if response.status == "completed" else None,
            usage=_usage(response.usage),
            latency_ms=latency_ms,
        )


def _usage(usage: Any) -> Usage | None:
    if usage is None:
        return None
    details = usage.input_tokens_details
    return Usage(
        input_tokens=usage.input_tokens,
        cached_tokens=details.cached_tokens or 0,
        cache_write_tokens=getattr(details, "cache_write_tokens", None) or 0,
        output_tokens=usage.output_tokens,
        reasoning_tokens=usage.output_tokens_details.reasoning_tokens or 0,
    )


def _explain(error: openai.OpenAIError) -> str:
    """Motivo sin copiar el mensaje original, que puede incluir parte de la clave o del texto."""
    if isinstance(error, openai.AuthenticationError):
        is_expired = error.code == "expired_secret_key"
        return "la clave de OpenAI está caducada" if is_expired else "OpenAI rechazó la clave"
    if isinstance(error, openai.PermissionDeniedError | openai.NotFoundError):
        return "la clave de OpenAI no da acceso a ese modelo"
    if isinstance(error, openai.RateLimitError):
        return "se alcanzó el límite de uso o de saldo de la cuenta de OpenAI"
    if isinstance(error, openai.APITimeoutError):
        return "OpenAI tardó demasiado en responder"
    if isinstance(error, openai.APIConnectionError):
        return "no hay conexión con OpenAI"
    if isinstance(error, openai.APIStatusError):
        return f"OpenAI respondió con el error {error.status_code}"
    return "la llamada a OpenAI falló"
