"""Reconoce el tipo de un archivo por su contenido y llama al lector que corresponde."""

import re
import warnings
import zipfile
from io import BytesIO
from pathlib import PurePosixPath

from pipequote.contracts.enums import DocumentKind, ExceptionCode, ParseStatus
from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawWarning,
    UnreadableFileError,
    squash,
)
from pipequote.infrastructure.documents.limits import (
    MAX_FILE_BYTES,
    MAX_UNZIPPED_BYTES,
    MAX_ZIP_ENTRIES,
)
from pipequote.infrastructure.documents.pdf import read_pdf
from pipequote.infrastructure.documents.text import decode, read_csv, read_txt
from pipequote.infrastructure.documents.xlsx import read_xlsx

_KINDS = {
    ".pdf": DocumentKind.PDF,
    ".xlsx": DocumentKind.XLSX,
    ".csv": DocumentKind.CSV,
    ".txt": DocumentKind.TXT,
}
_READERS = {
    DocumentKind.PDF: read_pdf,
    DocumentKind.XLSX: read_xlsx,
    DocumentKind.CSV: read_csv,
    DocumentKind.TXT: read_txt,
}
_WORKBOOK = b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")


def clean_filename(name: str) -> str:
    """Solo el nombre, sin carpetas. Sirve para mostrarlo: los originales se guardan por huella."""
    last = re.split(r"[\\/]", squash(name))[-1]
    return last[-150:].strip() or "archivo sin nombre"


def identify(filename: str, content: bytes) -> DocumentKind:
    """Tipo de archivo. La extensión y el contenido deben coincidir."""
    if not content:
        raise UnreadableFileError("el archivo está vacío")
    if len(content) > MAX_FILE_BYTES:
        raise UnreadableFileError(f"supera el límite de {MAX_FILE_BYTES // 1_000_000} MB")
    extension = PurePosixPath(filename).suffix.lower()
    kind = _KINDS.get(extension)
    if kind is None:
        raise UnreadableFileError(
            f"tipo de archivo no admitido ({extension or 'sin extensión'}); se leen PDF, XLSX, "
            "CSV y TXT"
        )
    if kind is DocumentKind.XLSX:
        _check_workbook(content)
    elif kind is DocumentKind.PDF:
        if b"%PDF-" not in content[:1024]:
            raise UnreadableFileError("el contenido no es un PDF")
    elif content.startswith((b"%PDF-", b"PK\x03\x04", _OLE)):
        raise UnreadableFileError("el contenido no es texto")
    else:
        decode(content)
    return kind


def _check_workbook(content: bytes) -> None:
    if content.startswith(_OLE):
        raise UnreadableFileError("tiene contraseña o es un Excel antiguo (.xls) renombrado")
    try:
        with zipfile.ZipFile(BytesIO(content)) as book:
            entries = book.infolist()
            if len(entries) > MAX_ZIP_ENTRIES or (
                sum(entry.file_size for entry in entries) > MAX_UNZIPPED_BYTES
            ):
                raise UnreadableFileError("el contenido descomprimido es demasiado grande")
            types = book.read("[Content_Types].xml")
            has_macros = any(entry.filename.endswith("vbaProject.bin") for entry in entries)
    except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError) as error:
        raise UnreadableFileError("el contenido no es un Excel válido") from error
    if has_macros:
        raise UnreadableFileError("contiene macros; pide una copia en formato .xlsx")
    if _WORKBOOK not in types:
        raise UnreadableFileError("el contenido no es un libro de Excel .xlsx")


def read_file(kind: DocumentKind, content: bytes) -> ParsedFile:
    """Lee un archivo ya identificado. Un archivo dañado da un aviso y no interrumpe al resto."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # las bibliotecas avisan de formatos que no usamos
            parsed = _READERS[kind](content)
    except UnreadableFileError as error:
        return _failed(str(error))
    except Exception as error:
        return _failed(f"el archivo está dañado o no es estándar ({type(error).__name__})")
    if not parsed.blocks and not parsed.warnings:
        return _failed("el archivo no contiene texto")
    return parsed


def _failed(reason: str) -> ParsedFile:
    warning = RawWarning(ExceptionCode.DOC_UNREADABLE, reason)
    return ParsedFile(ParseStatus.FAILED, None, [], [warning])
