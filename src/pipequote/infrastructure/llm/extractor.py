"""Lo que cualquier fuente de extracciones ofrece: el modelo en vivo o una grabación."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pipequote.contracts.enums import LlmMode
from pipequote.infrastructure.llm.prompt import ExtractionInput


class ModelUnavailableError(Exception):
    """No hubo respuesta. El mensaje es apto para mostrarse: nunca incluye la clave ni el texto."""


@dataclass(frozen=True)
class Usage:
    """Tokens informados por la API. `output_tokens` ya incluye los de razonamiento."""

    input_tokens: int
    cached_tokens: int
    cache_write_tokens: int
    output_tokens: int
    reasoning_tokens: int


@dataclass(frozen=True)
class ModelReply:
    """`text` nulo: el modelo respondió, pero se negó o no terminó."""

    model: str
    text: str | None
    usage: Usage | None = None
    latency_ms: int | None = None
    recorded_at: datetime | None = None


class Extractor(Protocol):
    @property
    def mode(self) -> LlmMode: ...

    def extract(self, request: ExtractionInput, model: str) -> ModelReply: ...
