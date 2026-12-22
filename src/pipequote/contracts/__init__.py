"""Contratos Pydantic entre módulos. Referencia: docs/04-contratos-json.md."""

from pipequote.contracts.base import Envelope
from pipequote.contracts.documents import DocumentBlocks, IngestedRequest
from pipequote.contracts.extraction import ExtractionPayload, ExtractionResult
from pipequote.contracts.matching import CandidateSet, CompatibilityReport, NormalizedRequest
from pipequote.contracts.quoting import AuditEvent, PricedQuote, ReviewDecision

CONTRACTS: dict[str, type[Envelope]] = {
    model.__name__: model
    for model in (
        IngestedRequest,
        DocumentBlocks,
        ExtractionResult,
        NormalizedRequest,
        CandidateSet,
        CompatibilityReport,
        ReviewDecision,
        PricedQuote,
        AuditEvent,
    )
}

__all__ = [
    "CONTRACTS",
    "AuditEvent",
    "CandidateSet",
    "CompatibilityReport",
    "DocumentBlocks",
    "ExtractionPayload",
    "ExtractionResult",
    "IngestedRequest",
    "NormalizedRequest",
    "PricedQuote",
    "ReviewDecision",
]
