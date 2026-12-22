"""Contratos de ingesta y lectura de documentos (M01 y M02)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from pipequote.contracts.base import ContractModel, Envelope, Id, Sha256, Text, Timestamp
from pipequote.contracts.enums import Channel, DocumentKind, ExceptionCode, ParseStatus


class IngestedDocument(ContractModel):
    document_id: Id
    kind: DocumentKind
    filename: Text | None
    sha256: Sha256
    size_bytes: Annotated[int, Field(ge=0)]


class RejectedFile(ContractModel):
    """Contenido recibido que no se lee. El código decide si alguien debe revisarlo."""

    filename: Text
    reason: Text
    code: Literal[ExceptionCode.DOC_UNREADABLE, ExceptionCode.DOCUMENT_NOTICE]


class IngestedRequest(Envelope):
    contract: Literal["IngestedRequest"] = "IngestedRequest"
    request_id: Id
    channel: Channel
    subject: Text | None
    sender: Text | None
    received_at: Timestamp
    content_hash: Sha256
    documents: list[IngestedDocument]
    rejected_files: list[RejectedFile]
    is_synthetic: bool


class BlockLocation(ContractModel):
    page_no: Id | None
    sheet_name: Text | None
    row_no: Id | None
    bbox: tuple[float, float, float, float] | None

    @model_validator(mode="after")
    def _must_point_somewhere(self) -> Self:
        if self.page_no is None and self.row_no is None:
            raise ValueError("un bloque debe indicar al menos su página o su fila")
        return self


class DocumentBlock(ContractModel):
    block_id: Text
    document_id: Id
    location: BlockLocation
    text: Text
    transcribed_by: Id | None
    """Persona que escribió el texto a la vista del original, si no lo leyó el programa."""


class ParseWarning(ContractModel):
    code: ExceptionCode
    document_id: Id
    location: BlockLocation | None
    detail: Text


class ParsedDocument(ContractModel):
    document_id: Id
    status: ParseStatus
    page_count: Annotated[int, Field(ge=0)] | None


class DocumentBlocks(Envelope):
    contract: Literal["DocumentBlocks"] = "DocumentBlocks"
    request_id: Id
    documents: list[ParsedDocument]
    blocks: list[DocumentBlock]
    warnings: list[ParseWarning]

    @model_validator(mode="after")
    def _unique_block_ids(self) -> Self:
        ids = [block.block_id for block in self.blocks]
        if len(ids) != len(set(ids)):
            raise ValueError("block_id repetido: las citas serían ambiguas")
        return self
