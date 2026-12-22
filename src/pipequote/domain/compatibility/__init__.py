"""Motor de compatibilidad: emite dictámenes, no aprueba ni elige."""

from pipequote.domain.compatibility.engine import ENGINE_VERSION, evaluate

__all__ = ["ENGINE_VERSION", "evaluate"]
