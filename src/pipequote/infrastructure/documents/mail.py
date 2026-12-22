"""Correos `.eml`: cuerpo, adjuntos y lo que no se puede leer. Nunca abre enlaces."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage, MIMEPart
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime

from pipequote.contracts.documents import RejectedFile
from pipequote.contracts.enums import ExceptionCode, ParseStatus
from pipequote.infrastructure.documents.blocks import (
    ParsedFile,
    RawBlock,
    UnreadableFileError,
    at_page,
    paragraphs,
    squash,
)
from pipequote.infrastructure.documents.html_text import read_html
from pipequote.infrastructure.documents.limits import LOGO_MAX_BYTES, MAX_EMAIL_BYTES, MAX_FILES
from pipequote.infrastructure.documents.reader import clean_filename
from pipequote.infrastructure.documents.text import decode


@dataclass(frozen=True)
class Email:
    subject: str | None
    sender: str | None
    sent_at: datetime | None
    body: ParsedFile
    attachments: list[tuple[str, bytes]]
    rejected: list[RejectedFile]


@dataclass
class _Parts:
    """Lo reunido al recorrer el mensaje. Un cuerpo es texto sin formato o HTML."""

    texts: list[list[str]] = field(default_factory=list)
    has_table: bool = False
    attachments: list[tuple[str, bytes]] = field(default_factory=list)
    images: list[tuple[str, int]] = field(default_factory=list)
    rejected: list[RejectedFile] = field(default_factory=list)


def read_email(content: bytes) -> Email:
    if len(content) > MAX_EMAIL_BYTES:
        raise UnreadableFileError(f"el correo supera {MAX_EMAIL_BYTES // 1_000_000} MB")
    message = BytesParser(policy=policy.default).parsebytes(content)
    if not message["from"] and not message["subject"]:
        raise UnreadableFileError("el archivo no parece un correo: no tiene remitente ni asunto")
    parts = _Parts()
    _collect(message, parts)
    if len(parts.attachments) > MAX_FILES:
        raise UnreadableFileError(f"el correo trae más de {MAX_FILES} adjuntos")

    texts = [text for group in parts.texts for text in group]
    blocks = [RawBlock(f"P1-B{n:02d}", at_page(1), text) for n, text in enumerate(texts, start=1)]
    return Email(
        subject=squash(str(message["subject"] or "")) or None,
        sender=squash(parseaddr(str(message["from"] or ""))[1]) or None,
        sent_at=_sent_at(message),
        body=ParsedFile(ParseStatus.OK, 1, blocks),
        attachments=parts.attachments,
        rejected=[*parts.rejected, *_unread_images(parts.images)],
    )


def _sent_at(message: EmailMessage) -> datetime | None:
    try:
        sent = parsedate_to_datetime(str(message["date"]))
    except (TypeError, ValueError):
        return None
    return sent.replace(tzinfo=UTC) if sent.tzinfo is None else sent.astimezone(UTC)


def _collect(part: MIMEPart, found: _Parts) -> None:
    kind = part.get_content_type()
    if kind == "message/rfc822":
        reason = "es otro correo adjunto: ábrelo y cárgalo como una solicitud aparte"
        name = clean_filename(part.get_filename() or "correo adjunto")
        found.rejected.append(
            RejectedFile(filename=name, reason=reason, code=ExceptionCode.DOC_UNREADABLE)
        )
    elif kind == "multipart/alternative":
        _choose_alternative(part, found)
    elif part.is_multipart():
        for child in part.iter_parts():
            _collect(child, found)
    else:
        _collect_leaf(part, kind, found)


def _choose_alternative(part: MIMEPart, found: _Parts) -> None:
    """Dos versiones del mismo cuerpo. Se prefiere el texto, salvo que el HTML traiga una tabla.

    Los programas de correo suelen convertir las tablas en líneas sueltas en la versión de texto.
    """
    versions = list[_Parts]()
    for child in part.iter_parts():
        version = _Parts()
        _collect(child, version)
        versions.append(version)
        found.attachments += version.attachments
        found.images += version.images
        found.rejected += version.rejected
    with_text = [version for version in versions if any(version.texts)]
    if with_text:
        best = next((version for version in with_text if version.has_table), with_text[0])
        found.texts += best.texts
        found.has_table |= best.has_table


def _collect_leaf(part: MIMEPart, kind: str, found: _Parts) -> None:
    payload = part.get_payload(decode=True)
    content = payload if isinstance(payload, bytes) else b""
    name = part.get_filename()
    is_attachment = name is not None or part.get_content_disposition() == "attachment"
    if kind in {"text/plain", "text/html"} and not is_attachment:
        text = _decode(content, part.get_content_charset())
        if kind == "text/html":
            texts, has_table = read_html(text)
            found.has_table |= has_table
        else:
            texts = [paragraph for _, paragraph in paragraphs(text)]
        found.texts.append(texts)
    elif kind.startswith("image/") and (
        part["content-id"] or part.get_content_disposition() == "inline"
    ):
        found.images.append((clean_filename(name or "imagen"), len(content)))
    elif content or is_attachment:
        found.attachments.append((clean_filename(name or "adjunto sin nombre"), content))


def _decode(content: bytes, charset: str | None) -> str:
    try:
        return content.decode(charset or "utf-8")
    except (LookupError, UnicodeDecodeError):
        return decode(content)


def _unread_images(images: list[tuple[str, int]]) -> list[RejectedFile]:
    """Una imagen grande puede ser una lista de materiales pegada; una pequeña, un logotipo."""
    rejected = [
        RejectedFile(
            filename=name,
            reason="es una imagen dentro del correo y su contenido no se lee",
            code=ExceptionCode.DOC_UNREADABLE,
        )
        for name, size in images
        if size >= LOGO_MAX_BYTES
    ]
    if small := [name for name, size in images if size < LOGO_MAX_BYTES]:
        rejected.append(
            RejectedFile(
                filename=", ".join(small),
                reason="imágenes pequeñas dentro del correo que no se leen",
                code=ExceptionCode.DOCUMENT_NOTICE,
            )
        )
    return rejected
