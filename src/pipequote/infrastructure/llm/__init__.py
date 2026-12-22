"""Acceso al modelo de IA: entrada sin datos personales, adaptador de OpenAI y grabaciones."""

from pipequote.infrastructure.llm.config import LlmSettings, load_settings
from pipequote.infrastructure.llm.extractor import (
    Extractor,
    ModelReply,
    ModelUnavailableError,
    Usage,
)
from pipequote.infrastructure.llm.prompt import ExtractionInput, build_input
from pipequote.infrastructure.llm.recordings import RecordedExtractor

__all__ = [
    "ExtractionInput",
    "Extractor",
    "LlmSettings",
    "ModelReply",
    "ModelUnavailableError",
    "RecordedExtractor",
    "Usage",
    "build_input",
    "load_settings",
]
