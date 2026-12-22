"""Solicitudes, líneas y sus atributos. Ninguna función confirma la transacción."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pipequote.contracts import (
    CompatibilityReport,
    DocumentBlocks,
    IngestedRequest,
    NormalizedRequest,
)
from pipequote.contracts.documents import (
    BlockLocation,
    DocumentBlock,
    IngestedDocument,
    ParsedDocument,
)
from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    DocumentKind,
    LineType,
    RequestStatus,
    RequirementKind,
    RequirementNature,
    SourceType,
    Uom,
    Verdict,
    Verification,
)
from pipequote.contracts.matching import NormalizedAttribute, NormalizedLine
from pipequote.infrastructure.db.connection import insert


def timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class RequestRow:
    request_id: int
    status: RequestStatus
    customer_name: str | None
    is_synthetic: bool


@dataclass(frozen=True)
class StoredLine:
    line_no: int
    line: NormalizedLine


@dataclass(frozen=True)
class CandidateRow:
    candidate_id: int
    product_id: int
    verdict: Verdict


# Solicitud --------------------------------------------------------------------------------------


def save_intake(
    connection: sqlite3.Connection,
    request: IngestedRequest,
    blocks: DocumentBlocks,
    storage_paths: Mapping[int, str],
    customer_id: int | None,
    status: RequestStatus,
) -> None:
    insert(
        connection,
        "request",
        request_id=request.request_id,
        customer_id=customer_id,
        channel=request.channel,
        subject=request.subject,
        sender=request.sender,
        received_at=timestamp(request.received_at),
        content_hash=request.content_hash,
        status=status,
        is_synthetic=int(request.is_synthetic),
    )
    parsed = {document.document_id: document for document in blocks.documents}
    for document in request.documents:
        number = document.document_id
        add_document(
            connection, request.request_id, document, parsed[number], storage_paths[number]
        )
    add_blocks(connection, blocks.blocks)


def add_document(
    connection: sqlite3.Connection,
    request_id: int,
    document: IngestedDocument,
    parsed: ParsedDocument,
    storage_path: str,
) -> None:
    insert(
        connection,
        "document",
        document_id=document.document_id,
        request_id=request_id,
        kind=document.kind,
        filename=document.filename,
        storage_path=storage_path,
        sha256=document.sha256,
        page_count=parsed.page_count,
        parse_status=parsed.status,
    )


def add_blocks(connection: sqlite3.Connection, blocks: Iterable[DocumentBlock]) -> None:
    for block in blocks:
        where = block.location
        insert(
            connection,
            "document_block",
            block_id=block.block_id,
            document_id=block.document_id,
            page_no=where.page_no,
            sheet_name=where.sheet_name,
            row_no=where.row_no,
            bbox=json.dumps(where.bbox) if where.bbox else None,
            text=block.text,
            transcribed_by=block.transcribed_by,
        )


def load_blocks(connection: sqlite3.Connection, request_id: int) -> list[DocumentBlock]:
    """Bloques vigentes, en el orden de los documentos. Excluye los archivos reemplazados."""
    rows = connection.execute(
        """
        SELECT b.* FROM document_block AS b JOIN document AS d USING (document_id)
        WHERE d.request_id = ? AND d.replaced_by IS NULL
        ORDER BY d.document_id, b.rowid
        """,
        (request_id,),
    )
    return [
        DocumentBlock(
            block_id=row["block_id"],
            document_id=row["document_id"],
            location=BlockLocation(
                page_no=row["page_no"],
                sheet_name=row["sheet_name"],
                row_no=row["row_no"],
                bbox=tuple(json.loads(row["bbox"])) if row["bbox"] else None,
            ),
            text=row["text"],
            transcribed_by=row["transcribed_by"],
        )
        for row in rows
    ]


def document_kind(connection: sqlite3.Connection, document_id: int) -> DocumentKind:
    row = connection.execute(
        "SELECT kind FROM document WHERE document_id = ?", (document_id,)
    ).fetchone()
    return DocumentKind(row["kind"])


def replace_document(connection: sqlite3.Connection, old_id: int, new_id: int) -> None:
    connection.execute(
        "UPDATE document SET replaced_by = ? WHERE document_id = ?", (new_id, old_id)
    )


def next_id(connection: sqlite3.Connection, table: Literal["request", "document"]) -> int:
    """Número que tendrá la próxima fila. Solo es fiable dentro de `transaction`."""
    query = f"SELECT coalesce(max({table}_id), 0) + 1 FROM {table}"  # noqa: S608
    return int(connection.execute(query).fetchone()[0])


def find_request(connection: sqlite3.Connection, content_hash: str) -> int | None:
    row = connection.execute(
        "SELECT request_id FROM request WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    return int(row["request_id"]) if row else None


def load_request(connection: sqlite3.Connection, request_id: int) -> RequestRow | None:
    row = connection.execute(
        """
        SELECT r.request_id, r.status, r.is_synthetic, c.name AS customer_name
        FROM request AS r LEFT JOIN customer AS c USING (customer_id)
        WHERE r.request_id = ?
        """,
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    return RequestRow(
        row["request_id"],
        RequestStatus(row["status"]),
        row["customer_name"],
        bool(row["is_synthetic"]),
    )


def set_customer(connection: sqlite3.Connection, request_id: int, customer_id: int) -> None:
    connection.execute(
        "UPDATE request SET customer_id = ? WHERE request_id = ?", (customer_id, request_id)
    )


def set_request_status(
    connection: sqlite3.Connection, request_id: int, status: RequestStatus
) -> None:
    connection.execute("UPDATE request SET status = ? WHERE request_id = ?", (status, request_id))


# Líneas -----------------------------------------------------------------------------------------


def save_normalized(
    connection: sqlite3.Connection, normalized: NormalizedRequest
) -> dict[int, int]:
    """Guarda requisitos, líneas y atributos. Devuelve el `line_id` definitivo de cada línea."""
    requirement_ids = {
        requirement.requirement_ref: insert(
            connection,
            "requirement",
            request_id=normalized.request_id,
            nature=requirement.nature,
            kind=requirement.kind,
            attribute_code=requirement.attribute_code,
            description_raw=requirement.value_raw,
            block_id=requirement.block_id,
            billing=Billing.UNDECIDED,
        )
        for requirement in normalized.requirements
    }
    line_ids = {}
    for line in normalized.lines:
        is_service = line.line_type is LineType.SERVICE
        line_ids[line.line_id] = line_id = insert(
            connection,
            "request_line",
            request_id=normalized.request_id,
            line_no=line.line_id,
            line_type=line.line_type,
            category_code=line.category_code,
            requirement_id=requirement_ids[line.source_ref] if is_service else None,
            description_raw=line.description_raw,
            source_ref=line.source_ref,
            quantity_raw=line.quantity_raw,
            quantity_e3=line.quantity_e3,
            uom_raw=line.uom_raw,
            uom=line.uom,
        )
        for attribute in line.attributes:
            _insert_attribute(connection, line_id, attribute)
    for requirement in normalized.requirements:
        for local_id in requirement.line_ids:
            insert(
                connection,
                "requirement_line",
                requirement_id=requirement_ids[requirement.requirement_ref],
                line_id=line_ids[local_id],
            )
    return line_ids


def load_lines(connection: sqlite3.Connection, request_id: int) -> list[StoredLine]:
    rows = connection.execute(
        "SELECT * FROM request_line WHERE request_id = ? ORDER BY line_no", (request_id,)
    ).fetchall()
    return [_to_line(connection, row) for row in rows]


def load_line(connection: sqlite3.Connection, line_id: int) -> tuple[int, StoredLine] | None:
    """Solicitud a la que pertenece y línea con sus valores vigentes."""
    row = connection.execute("SELECT * FROM request_line WHERE line_id = ?", (line_id,)).fetchone()
    return (row["request_id"], _to_line(connection, row)) if row else None


def _to_line(connection: sqlite3.Connection, row: sqlite3.Row) -> StoredLine:
    attributes = [
        NormalizedAttribute(
            code=AttributeCode(item["attribute_code"]),
            raw_value=item["raw_value"],
            norm_value=item["norm_value"],
            source_type=SourceType(item["source_type"]),
            verification=Verification(item["verification"]),
            rule_id=item["rule_id"],
            block_id=item["block_id"],
            quote=item["quote"],
        )
        for item in connection.execute(
            "SELECT * FROM line_attribute WHERE line_id = ? AND superseded_by IS NULL",
            (row["line_id"],),
        )
    ]
    line = NormalizedLine(
        line_id=row["line_id"],
        source_ref=row["source_ref"] or f"L{row['line_no']}",
        line_type=LineType(row["line_type"]),
        category_code=Category(row["category_code"]) if row["category_code"] else None,
        description_raw=row["description_raw"],
        quantity_raw=row["quantity_raw"],
        quantity_e3=row["quantity_e3"],
        uom_raw=row["uom_raw"],
        uom=Uom(row["uom"]) if row["uom"] else None,
        attributes=sorted(attributes, key=lambda item: list(AttributeCode).index(item.code)),
    )
    return StoredLine(row["line_no"], line)


def _next_line_no(connection: sqlite3.Connection, request_id: int) -> int:
    (line_no,) = connection.execute(
        "SELECT coalesce(max(line_no), 0) + 1 FROM request_line WHERE request_id = ?", (request_id,)
    ).fetchone()
    return int(line_no)


def add_product_line(connection: sqlite3.Connection, request_id: int, line: NormalizedLine) -> int:
    """Línea escrita por una persona: no hay texto del cliente que conservar."""
    line_id = insert(
        connection,
        "request_line",
        request_id=request_id,
        line_no=_next_line_no(connection, request_id),
        line_type=LineType.PRODUCT,
        category_code=line.category_code,
        description_raw=line.description_raw,
        quantity_e3=line.quantity_e3,
        uom=line.uom,
    )
    for attribute in line.attributes:
        _insert_attribute(connection, line_id, attribute)
    return line_id


def add_requirement(
    connection: sqlite3.Connection,
    request_id: int,
    nature: RequirementNature,
    kind: RequirementKind,
    description: str,
    billing: Billing,
) -> int:
    return insert(
        connection,
        "requirement",
        request_id=request_id,
        nature=nature,
        kind=kind,
        description_raw=description,
        billing=billing,
    )


def add_service_line(
    connection: sqlite3.Connection, request_id: int, requirement_id: int, description: str
) -> int:
    return insert(
        connection,
        "request_line",
        request_id=request_id,
        line_no=_next_line_no(connection, request_id),
        line_type=LineType.SERVICE,
        requirement_id=requirement_id,
        description_raw=description,
    )


def update_line(
    connection: sqlite3.Connection,
    line_id: int,
    category: Category | None,
    quantity_e3: int | None,
    uom: Uom | None,
) -> None:
    connection.execute(
        "UPDATE request_line SET category_code = ?, quantity_e3 = ?, uom = ? WHERE line_id = ?",
        (category, quantity_e3, uom, line_id),
    )


# Atributos --------------------------------------------------------------------------------------


def _insert_attribute(
    connection: sqlite3.Connection, line_id: int, attribute: NormalizedAttribute
) -> int:
    return insert(
        connection,
        "line_attribute",
        line_id=line_id,
        attribute_code=attribute.code,
        raw_value=attribute.raw_value,
        norm_value=attribute.norm_value,
        source_type=attribute.source_type,
        verification=attribute.verification,
        rule_id=attribute.rule_id,
        block_id=attribute.block_id,
        quote=attribute.quote,
    )


def sync_attributes(
    connection: sqlite3.Connection, line_id: int, wanted: Iterable[NormalizedAttribute]
) -> None:
    """Deja vigentes los valores indicados. Los anteriores se conservan y apuntan a su reemplazo.

    Un valor retirado sin reemplazo apunta a sí mismo.
    """
    stored = load_line(connection, line_id)
    current = {item.code: item for item in stored[1].line.attributes} if stored else {}
    target = {item.code: item for item in wanted}
    for code in current.keys() | target.keys():
        if current.get(code) == target.get(code):
            continue
        row = connection.execute(
            """
            SELECT line_attribute_id FROM line_attribute
            WHERE line_id = ? AND attribute_code = ? AND superseded_by IS NULL
            """,
            (line_id, code),
        ).fetchone()
        if row is not None:
            # Primero se retira: solo puede haber un valor vigente por atributo.
            _supersede(connection, row[0], row[0])
        if code in target:
            new_id = _insert_attribute(connection, line_id, target[code])
            if row is not None:
                _supersede(connection, row[0], new_id)


def _supersede(connection: sqlite3.Connection, old_id: int, new_id: int) -> None:
    connection.execute(
        "UPDATE line_attribute SET superseded_by = ? WHERE line_attribute_id = ?", (new_id, old_id)
    )


# Dictámenes -------------------------------------------------------------------------------------


def retire_candidates(connection: sqlite3.Connection, line_id: int) -> None:
    connection.execute(
        "UPDATE match_candidate SET is_current = 0 WHERE line_id = ? AND is_current = 1",
        (line_id,),
    )


def save_report(
    connection: sqlite3.Connection, report: CompatibilityReport, evaluated_at: datetime
) -> None:
    for result in report.results:
        candidate_id = insert(
            connection,
            "match_candidate",
            line_id=report.line_id,
            product_id=result.product_id,
            verdict=result.verdict,
            rank=result.rank,
            engine_version=report.engine_version,
            evaluated_at=timestamp(evaluated_at),
            is_current=1,
        )
        for check in result.checks:
            insert(
                connection,
                "match_check",
                candidate_id=candidate_id,
                attribute_code=check.attribute_code,
                requested_value=check.requested,
                offered_value=check.offered,
                result=check.result,
                equivalence_id=check.equivalence_id,
            )


def load_candidates(connection: sqlite3.Connection, line_id: int) -> list[CandidateRow]:
    return [
        CandidateRow(row["candidate_id"], row["product_id"], Verdict(row["verdict"]))
        for row in connection.execute(
            "SELECT * FROM match_candidate WHERE line_id = ? AND is_current = 1 ORDER BY rank",
            (line_id,),
        )
    ]
