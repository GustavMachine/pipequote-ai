"""Reproduce respuestas guardadas: la demo funciona sin red, sin clave y sin costo."""

import json
from datetime import datetime
from pathlib import Path

from pipequote.contracts.enums import LlmMode
from pipequote.infrastructure.llm.extractor import ModelReply, ModelUnavailableError
from pipequote.infrastructure.llm.prompt import PROMPT_VERSION, ExtractionInput

HANDWRITTEN = "HANDWRITTEN"
"""Se guarda en lugar del modelo cuando la respuesta la escribió una persona."""


class RecordedExtractor:
    """Busca por la huella de los documentos. Si no hay grabación, no inventa una respuesta."""

    mode = LlmMode.RECORDED

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def extract(self, request: ExtractionInput, model: str) -> ModelReply:
        for path in sorted(self._directory.glob("*.json")):
            recording = json.loads(path.read_text(encoding="utf-8"))
            if recording["content_hash"] == request.content_hash:
                return ModelReply(
                    model=recording["model"],
                    text=json.dumps(recording["output"], ensure_ascii=False),
                    recorded_at=datetime.fromisoformat(recording["recorded_at"]),
                )
        raise ModelUnavailableError("no hay una respuesta grabada para estos documentos")


def render_recording(
    request: ExtractionInput, model: str, output: str, recorded_at: datetime
) -> str:
    """`model` es el que respondió, o `HANDWRITTEN`."""
    recording = {
        "model": model,
        "recorded_at": recorded_at.isoformat(),
        "prompt_version": PROMPT_VERSION,
        "content_hash": request.content_hash,
        "output": json.loads(output),
    }
    return json.dumps(recording, ensure_ascii=False, indent=2) + "\n"
