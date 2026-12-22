"""Entrada de solicitudes: correos, archivos sueltos y lo que no se pudo leer (M01 y M02).

La lectura se completa antes de interpretar la solicitud: los bloques son la evidencia de todo lo
posterior y no cambian después.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import JsonValue

from pipequote.contracts import DocumentBlocks, IngestedRequest
from pipequote.contracts.documents import (
    BlockLocation,
    DocumentBlock,
    IngestedDocument,
    ParsedDocument,
    ParseWarning,
    RejectedFile,
)
from pipequote.contracts.enums import (
    Channel,
    DocumentKind,
    ExceptionCode,
    ExceptionStatus,
    ParseStatus,
    RequestStatus,
)
from pipequote.domain.exceptions import CATALOG, Finding
from pipequote.domain.review import CAN_CORRECT_DATA, CAN_SET_AMOUNTS
from pipequote.domain.screening import find_suspicious
from pipequote.infrastructure.db import request_store, review_store
from pipequote.infrastructure.db.connection import insert, transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.documents import (
    ParsedFile,
    UnreadableFileError,
    clean_filename,
    identify,
    load_original,
    read_email,
    read_file,
    store_original,
)
from pipequote.infrastructure.documents.limits import MAX_FILES
from pipequote.services.common import Actor, QuoteTerms, ServiceError, require_role, require_text
from pipequote.services.evaluation import refresh

READING_CODES = frozenset(
    {
        ExceptionCode.DOC_UNREADABLE,
        ExceptionCode.PAGE_WITHOUT_TEXT,
        ExceptionCode.FORMULA_WITHOUT_VALUE,
        ExceptionCode.SUSPICIOUS_CONTENT,
        ExceptionCode.DOCUMENT_NOTICE,
    }
)
# Mientras la solicitud no se haya interpretado, sus documentos todavía pueden cambiar.
_BEFORE_REVIEW = frozenset(
    {RequestStatus.RECEIVED, RequestStatus.PARSED, RequestStatus.MANUAL_ENTRY, RequestStatus.FAILED}
)


@dataclass(frozen=True)
class Receipt:
    """`is_duplicate`: ya se había recibido, y `request_id` es la solicitud anterior."""

    request_id: int
    is_duplicate: bool


@dataclass(frozen=True)
class _File:
    """Un original leído que todavía no tiene número."""

    kind: DocumentKind
    filename: str | None
    content: bytes
    parsed: ParsedFile


# Recepción --------------------------------------------------------------------------------------


def receive_email(
    connection: sqlite3.Connection,
    content: bytes,
    originals: Path,
    actor: Actor,
    *,
    is_synthetic: bool,
    customer_id: int | None = None,
) -> Receipt:
    """Registra un `.eml`. El correo entero queda como original del cuerpo.

    Dos copias del mismo correo son un duplicado, aunque las exportara otro programa. El mismo
    contenido enviado en otro momento es una solicitud nueva.
    """
    try:
        email = read_email(content)
    except UnreadableFileError as error:
        raise ServiceError(str(error)) from error
    attachments, rejected = _read_all(email.attachments)
    return _receive(
        connection,
        [_File(DocumentKind.EMAIL_BODY, None, content, email.body), *attachments],
        [*rejected, *email.rejected],
        originals,
        actor,
        channel=Channel.EML,
        fingerprint=[
            email.sender,
            email.subject,
            email.sent_at.isoformat() if email.sent_at else None,
            *(block.text for block in email.body.blocks),
            *(_sha256(data) for _, data in email.attachments),
        ],
        subject=email.subject,
        sender=email.sender,
        received_at=email.sent_at or actor.at,
        is_synthetic=is_synthetic,
        customer_id=customer_id,
    )


def receive_files(
    connection: sqlite3.Connection,
    uploads: Sequence[tuple[str, bytes]],
    originals: Path,
    actor: Actor,
    *,
    is_synthetic: bool,
    subject: str | None = None,
    customer_id: int | None = None,
) -> Receipt:
    """Registra archivos sueltos, como pares de nombre y contenido."""
    if not uploads:
        raise ServiceError("no hay ningún archivo")
    if len(uploads) > MAX_FILES:
        raise ServiceError(f"se admiten hasta {MAX_FILES} archivos por solicitud")
    files, rejected = _read_all((clean_filename(name), data) for name, data in uploads)
    return _receive(
        connection,
        files,
        rejected,
        originals,
        actor,
        channel=Channel.MANUAL,
        fingerprint=sorted(_sha256(data) for _, data in uploads),
        subject=subject,
        sender=None,
        received_at=actor.at,
        is_synthetic=is_synthetic,
        customer_id=customer_id,
    )


def _read_all(uploads: Iterable[tuple[str, bytes]]) -> tuple[list[_File], list[RejectedFile]]:
    files, rejected = list[_File](), list[RejectedFile]()
    for name, content in uploads:
        try:
            kind = identify(name, content)
        except UnreadableFileError as error:
            rejected.append(
                RejectedFile(filename=name, reason=str(error), code=ExceptionCode.DOC_UNREADABLE)
            )
        else:
            files.append(_File(kind, name, content, read_file(kind, content)))
    return files, rejected


def _receive(
    connection: sqlite3.Connection,
    files: list[_File],
    rejected: list[RejectedFile],
    originals: Path,
    actor: Actor,
    *,
    channel: Channel,
    fingerprint: Sequence[str | None],
    subject: str | None,
    sender: str | None,
    received_at: datetime,
    is_synthetic: bool,
    customer_id: int | None,
) -> Receipt:
    content_hash = _sha256(json.dumps([channel, *fingerprint]).encode())
    with transaction(connection):
        require_role(connection, actor, CAN_CORRECT_DATA)
        previous = request_store.find_request(connection, content_hash)
        if previous is not None:
            _audit(connection, actor, previous, "DUPLICATE_RECEIVED")
            return Receipt(previous, is_duplicate=True)
        request_id = request_store.next_id(connection, "request")
        first = request_store.next_id(connection, "document")
        numbered = list(enumerate(files, start=first))
        request = IngestedRequest(
            request_id=request_id,
            channel=channel,
            subject=subject,
            sender=sender,
            received_at=received_at,
            content_hash=content_hash,
            documents=[_describe(number, file) for number, file in numbered],
            rejected_files=rejected,
            is_synthetic=is_synthetic,
        )
        blocks = DocumentBlocks(
            request_id=request_id,
            documents=[_outcome(number, file) for number, file in numbered],
            blocks=[b for number, file in numbered for b in _blocks(request_id, number, file)],
            warnings=[w for number, file in numbered for w in _warnings(number, file)],
        )
        paths = {number: store_original(originals, file.content) for number, file in numbered}
        _register(connection, request, blocks, paths, customer_id, actor.at)
        after: dict[str, JsonValue] = {
            "documents": len(request.documents),
            "blocks": len(blocks.blocks),
            "rejected_files": len(rejected),
        }
        _audit(connection, actor, request_id, "RECEIVED", after)
    return Receipt(request_id, is_duplicate=False)


def register_request(
    connection: sqlite3.Connection,
    request: IngestedRequest,
    blocks: DocumentBlocks,
    *,
    storage_paths: Mapping[int, str],
    at: datetime,
    customer_id: int | None = None,
) -> None:
    """Guarda una solicitud que ya se leyó, a partir de sus contratos."""
    if blocks.request_id != request.request_id:
        raise ServiceError("los bloques pertenecen a otra solicitud")
    with transaction(connection):
        _register(connection, request, blocks, storage_paths, customer_id, at)


def _register(
    connection: sqlite3.Connection,
    request: IngestedRequest,
    blocks: DocumentBlocks,
    storage_paths: Mapping[int, str],
    customer_id: int | None,
    at: datetime,
) -> None:
    request_id = request.request_id
    request_store.save_intake(
        connection, request, blocks, storage_paths, customer_id, RequestStatus.RECEIVED
    )
    for file in request.rejected_files:
        finding = Finding(file.code, {"filename": file.filename, "detail": file.reason})
        review_store.open_exception(connection, request_id, None, finding, at)
    names = {document.document_id: document.filename for document in request.documents}
    _open_findings(connection, request_id, names, blocks.blocks, blocks.warnings, at)
    _update_status(connection, request_id)


def register_customer(
    connection: sqlite3.Connection, name: str, tax_id: str, actor: Actor, *, is_synthetic: bool
) -> int:
    """Da de alta un cliente, o devuelve el que ya tiene ese nombre o ese RUC."""
    name, tax_id = " ".join(name.split()), "".join(tax_id.split())
    if not name:
        raise ServiceError("falta el nombre del cliente")
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        for row in connection.execute("SELECT customer_id, name, tax_id FROM customer"):
            if row["name"].casefold() == name.casefold() or (tax_id and row["tax_id"] == tax_id):
                return int(row["customer_id"])
        return insert(
            connection, "customer", name=name, tax_id=tax_id or None, is_synthetic=int(is_synthetic)
        )


def assign_customer(
    connection: sqlite3.Connection,
    request_id: int,
    customer_id: int,
    terms: QuoteTerms,
    actor: Actor,
) -> None:
    """Identifica a quién se cotiza. Lo decide una persona: el remitente no basta como prueba."""
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        request = request_store.load_request(connection, request_id)
        if request is None:
            raise ServiceError("la solicitud no existe")
        found = connection.execute(
            "SELECT name FROM customer WHERE customer_id = ?", (customer_id,)
        ).fetchone()
        if found is None:
            raise ServiceError("el cliente no está registrado")
        if found["name"] == request.customer_name:
            return
        request_store.set_customer(connection, request_id, customer_id)
        if request_store.load_lines(connection, request_id):
            # Una cotización pendiente de aprobar iba dirigida a otro cliente.
            refresh(
                connection,
                request_id,
                load_knowledge(connection),
                terms,
                at=actor.at,
                user_id=actor.user_id,
                note="cambió el cliente",
            )
        after: dict[str, JsonValue] = {"customer": found["name"], "before": request.customer_name}
        _audit(connection, actor, request_id, "ASSIGN_CUSTOMER", after)


# Resolución de lo que no se pudo leer -----------------------------------------------------------


def dismiss_reading_issue(
    connection: sqlite3.Connection, exception_id: int, actor: Actor, reason: str
) -> None:
    """Confirma que lo no leído carece de requisitos, o que el aviso ya se revisó."""
    with transaction(connection):
        issue = _issue(connection, exception_id, actor)
        _close(connection, issue, ExceptionStatus.DISMISSED, actor, reason)
        _finish(connection, issue, actor, "DISMISS_READING_ISSUE", reason)


def transcribe(
    connection: sqlite3.Connection, exception_id: int, text: str, actor: Actor, reason: str
) -> list[str]:
    """Añade lo que una persona lee en el original. Devuelve los bloques creados, uno por línea.

    Quedan marcados con su autor: no se confunden con el texto que leyó el programa.
    """
    with transaction(connection):
        issue = _issue(connection, exception_id, actor)
        _require_before_review(connection, issue)
        document_id = _document_id(issue)
        if document_id is None:
            raise ServiceError("ese archivo no se guardó: reemplázalo o descártalo con un motivo")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            raise ServiceError("falta escribir el texto")
        prefix = f"R{issue.request_id}-D{document_id}-T"
        existing = request_store.load_blocks(connection, issue.request_id)
        start = sum(block.block_id.startswith(prefix) for block in existing) + 1
        blocks = [
            DocumentBlock(
                block_id=f"{prefix}{number:02d}",
                document_id=document_id,
                location=_location(issue),
                text=line,
                transcribed_by=actor.user_id,
            )
            for number, line in enumerate(lines, start=start)
        ]
        request_store.add_blocks(connection, blocks)
        _close(connection, issue, ExceptionStatus.RESOLVED, actor, reason)
        created = [block.block_id for block in blocks]
        _finish(connection, issue, actor, "TRANSCRIBE", reason, {"blocks": [*created]})
        return created


def replace_file(
    connection: sqlite3.Connection,
    exception_id: int,
    filename: str,
    content: bytes,
    originals: Path,
    actor: Actor,
    reason: str,
) -> int:
    """Cambia el archivo con problemas por otra copia. Devuelve el número del documento nuevo.

    El anterior se conserva, pero su contenido deja de contar y sus avisos se cierran.
    """
    name = clean_filename(filename)
    try:
        kind = identify(name, content)
    except UnreadableFileError as error:
        raise ServiceError(f"tampoco se puede leer «{name}»: {error}") from error
    file = _File(kind, name, content, read_file(kind, content))
    if file.parsed.status is ParseStatus.FAILED:
        raise ServiceError(f"tampoco se puede leer «{name}»: {file.parsed.warnings[0].detail}")
    with transaction(connection):
        issue = _issue(connection, exception_id, actor)
        _require_before_review(connection, issue)
        request_id, old_id = issue.request_id, _document_id(issue)
        new_id = request_store.next_id(connection, "document")
        replaced = [issue]
        if old_id is not None:
            if request_store.document_kind(connection, old_id) is DocumentKind.EMAIL_BODY:
                raise ServiceError("el cuerpo del correo no se puede reemplazar")
            replaced = [
                other
                for other in review_store.open_exceptions(connection, request_id)
                if other.code in READING_CODES and _document_id(other) == old_id
            ]
        path = store_original(originals, content)
        request_store.add_document(
            connection, request_id, _describe(new_id, file), _outcome(new_id, file), path
        )
        if old_id is not None:
            request_store.replace_document(connection, old_id, new_id)
        for other in replaced:
            _close(connection, other, ExceptionStatus.RESOLVED, actor, reason)
        blocks, warnings = _blocks(request_id, new_id, file), _warnings(new_id, file)
        request_store.add_blocks(connection, blocks)
        _open_findings(connection, request_id, {new_id: name}, blocks, warnings, actor.at)
        after: dict[str, JsonValue] = {"document_id": new_id, "replaced_document_id": old_id}
        _finish(connection, issue, actor, "REPLACE_FILE", reason, after)
        return new_id


def original_file(
    connection: sqlite3.Connection, document_id: int, originals: Path
) -> tuple[str, bytes]:
    """Nombre y contenido del archivo tal como llegó. El del cuerpo del correo es el `.eml`."""
    row = connection.execute(
        "SELECT filename, storage_path, sha256 FROM document WHERE document_id = ?", (document_id,)
    ).fetchone()
    if row is None:
        raise ServiceError(f"no existe el documento {document_id}")
    content = load_original(originals, row["storage_path"], row["sha256"])
    if content is None:
        raise ServiceError("el archivo original falta o se modificó después de recibirlo")
    return row["filename"] or "correo.eml", content


# Piezas internas --------------------------------------------------------------------------------


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _describe(number: int, file: _File) -> IngestedDocument:
    return IngestedDocument(
        document_id=number,
        kind=file.kind,
        filename=file.filename,
        sha256=_sha256(file.content),
        size_bytes=len(file.content),
    )


def _outcome(number: int, file: _File) -> ParsedDocument:
    parsed = file.parsed
    return ParsedDocument(document_id=number, status=parsed.status, page_count=parsed.page_count)


def _blocks(request_id: int, number: int, file: _File) -> list[DocumentBlock]:
    return [
        DocumentBlock(
            block_id=f"R{request_id}-D{number}-{block.ref}",
            document_id=number,
            location=block.location,
            text=block.text,
            transcribed_by=None,
        )
        for block in file.parsed.blocks
    ]


def _warnings(number: int, file: _File) -> list[ParseWarning]:
    return [
        ParseWarning(
            code=warning.code,
            document_id=number,
            location=warning.location,
            detail=warning.detail,
        )
        for warning in file.parsed.warnings
    ]


def _open_findings(
    connection: sqlite3.Connection,
    request_id: int,
    names: Mapping[int, str | None],
    blocks: Sequence[DocumentBlock],
    warnings: Sequence[ParseWarning],
    at: datetime,
) -> None:
    """Abre una excepción por aviso de lectura, y otra por cada bloque con texto sospechoso."""
    findings = [
        Finding(
            warning.code,
            {
                "document_id": warning.document_id,
                "filename": names[warning.document_id],
                "detail": warning.detail,
                "location": warning.location.model_dump() if warning.location else None,
            },
        )
        for warning in warnings
    ]
    findings += [
        Finding(
            ExceptionCode.SUSPICIOUS_CONTENT,
            {
                "document_id": block.document_id,
                "filename": names[block.document_id],
                "detail": f"parece una orden para el programa: «{fragment}»",
                "block_id": block.block_id,
            },
        )
        for block in blocks
        if (fragment := find_suspicious(block.text))
    ]
    for finding in findings:
        review_store.open_exception(connection, request_id, None, finding, at)


def _update_status(connection: sqlite3.Connection, request_id: int) -> None:
    """PARSED con algún bloque; sin ninguno, depende de si aún se puede recuperar algo."""
    if request_store.load_blocks(connection, request_id):
        status = RequestStatus.PARSED
    elif review_store.open_blocking_codes(connection, request_id):
        status = RequestStatus.RECEIVED
    else:
        status = RequestStatus.FAILED
    request_store.set_request_status(connection, request_id, status)


def _issue(
    connection: sqlite3.Connection, exception_id: int, actor: Actor
) -> review_store.ExceptionRow:
    require_role(connection, actor, CAN_CORRECT_DATA)
    issue = review_store.load_open_exception(connection, exception_id)
    if issue is None:
        raise ServiceError("la excepción no existe o ya fue resuelta")
    if issue.code not in READING_CODES:
        raise ServiceError(f"«{CATALOG[issue.code].label}» no se resuelve en la lectura")
    return issue


def _is_before_review(connection: sqlite3.Connection, request_id: int) -> bool:
    request = request_store.load_request(connection, request_id)
    return request is not None and request.status in _BEFORE_REVIEW


def _require_before_review(
    connection: sqlite3.Connection, issue: review_store.ExceptionRow
) -> None:
    if not _is_before_review(connection, issue.request_id):
        raise ServiceError("la solicitud ya se interpretó: sus documentos no pueden cambiar")


def _document_id(issue: review_store.ExceptionRow) -> int | None:
    number = issue.detail.get("document_id")
    return number if isinstance(number, int) else None


def _location(issue: review_store.ExceptionRow) -> BlockLocation:
    """Posición del aviso. Si afecta al archivo entero, se usa la página 1."""
    if location := issue.detail.get("location"):
        return BlockLocation.model_validate_json(json.dumps(location))
    return BlockLocation(page_no=1, sheet_name=None, row_no=None, bbox=None)


def _close(
    connection: sqlite3.Connection,
    issue: review_store.ExceptionRow,
    status: ExceptionStatus,
    actor: Actor,
    reason: str,
) -> None:
    review_store.close_exception(
        connection,
        issue.exception_id,
        status,
        at=actor.at,
        user_id=actor.user_id,
        note=require_text(reason),
    )


def _finish(
    connection: sqlite3.Connection,
    issue: review_store.ExceptionRow,
    actor: Actor,
    action: str,
    reason: str,
    after: dict[str, JsonValue] | None = None,
) -> None:
    """Recalcula el estado, salvo que la solicitud ya esté en revisión, y deja constancia."""
    if _is_before_review(connection, issue.request_id):
        _update_status(connection, issue.request_id)
    detail: dict[str, JsonValue] = {
        "exception_id": issue.exception_id,
        "code": issue.code,
        "reason": reason.strip(),
    }
    _audit(connection, actor, issue.request_id, action, detail | (after or {}))


def _audit(
    connection: sqlite3.Connection,
    actor: Actor,
    request_id: int,
    action: str,
    after: dict[str, JsonValue] | None = None,
) -> None:
    review_store.add_audit_event(
        connection,
        at=actor.at,
        user_id=actor.user_id,
        entity="request",
        entity_id=request_id,
        action=action,
        after=after,
    )
