"""Archivo de originales. El nombre es la huella: nunca se usa el nombre que envió el cliente."""

import hashlib
import os
import tempfile
from pathlib import Path


def store_original(directory: Path, content: bytes) -> str:
    """Guarda el archivo tal como llegó y devuelve su ruta relativa."""
    digest = hashlib.sha256(content).hexdigest()
    relative = f"{digest[:2]}/{digest}"
    target = directory / relative
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        # Se escribe aparte y se renombra: un corte no deja un original incompleto.
        handle, temporary = tempfile.mkstemp(dir=target.parent)
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        Path(temporary).replace(target)
    return relative


def load_original(directory: Path, relative: str, sha256: str) -> bytes | None:
    """El archivo guardado, o `None` si falta o no es el que se recibió."""
    try:
        content = (directory / relative).read_bytes()
    except OSError:
        return None
    return content if hashlib.sha256(content).hexdigest() == sha256 else None
