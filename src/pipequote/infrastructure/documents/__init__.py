"""Lectores de documentos. Convierten archivos en bloques de texto con su posición exacta.

Regla común: nada se omite en silencio. Lo que no se puede leer genera un aviso.
"""

from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawBlock,
    RawWarning,
    UnreadableFileError,
)
from pipequote.infrastructure.documents.mail import Email, read_email
from pipequote.infrastructure.documents.reader import clean_filename, identify, read_file
from pipequote.infrastructure.documents.storage import load_original, store_original

__all__ = [
    "Email",
    "ParsedFile",
    "RawBlock",
    "RawWarning",
    "UnreadableFileError",
    "clean_filename",
    "identify",
    "load_original",
    "read_email",
    "read_file",
    "store_original",
]
