"""Contratos de normalización, catálogo y compatibilidad (M04, M05 y M06)."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from pipequote.contracts.base import (
    ContractModel,
    Envelope,
    Id,
    QuantityE3,
    Text,
    Timestamp,
    UnitPriceE4,
)
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    CheckResult,
    Criticality,
    Currency,
    ExceptionCode,
    LineType,
    PriceStatus,
    RequirementKind,
    RequirementNature,
    Role,
    SearchStrategy,
    SourceType,
    StockStatus,
    Uom,
    Verdict,
    Verification,
)


class NormalizedAttribute(ContractModel):
    code: AttributeCode
    raw_value: Text | None
    norm_value: Text | None
    source_type: SourceType
    verification: Verification
    rule_id: Text | None
    block_id: Text | None
    quote: Text | None

    @model_validator(mode="after")
    def _provenance_is_coherent(self) -> Self:
        if (self.norm_value is None) != (self.verification is Verification.PENDING):
            raise ValueError("un atributo está PENDING si, y solo si, no tiene valor canónico")
        if self.source_type is SourceType.CUSTOMER_DOC and None in (self.block_id, self.quote):
            raise ValueError("un dato del cliente exige su cita y el bloque de donde salió")
        return self


class NormalizedLine(ContractModel):
    line_id: Id
    source_ref: Text
    line_type: LineType
    category_code: Category | None
    description_raw: Text
    quantity_raw: Text | None
    quantity_e3: QuantityE3 | None
    uom_raw: Text | None
    uom: Uom | None
    attributes: list[NormalizedAttribute]

    @model_validator(mode="after")
    def _attributes_are_unique(self) -> Self:
        codes = [attribute.code for attribute in self.attributes]
        if len(codes) != len(set(codes)):
            raise ValueError("cada atributo tiene un solo valor vigente por línea")
        return self


class NormalizedRequirement(ContractModel):
    """`attribute_code` nulo en una restricción significa que ningún atributo la representa."""

    requirement_ref: Text
    nature: RequirementNature
    kind: RequirementKind
    value_raw: Text
    block_id: Text
    line_ids: list[Id]
    attribute_code: AttributeCode | None


class MissingAttribute(ContractModel):
    line_id: Id
    attribute_code: AttributeCode
    criticality: Criticality


class ConflictingValue(ContractModel):
    norm_value: Text
    block_id: Text


class AttributeConflict(ContractModel):
    line_id: Id
    attribute_code: AttributeCode
    values: Annotated[list[ConflictingValue], Field(min_length=2)]


class NormalizedRequest(Envelope):
    contract: Literal["NormalizedRequest"] = "NormalizedRequest"
    request_id: Id
    ruleset_version: Text
    lines: list[NormalizedLine]
    missing: list[MissingAttribute]
    conflicts: list[AttributeConflict]
    requirements: list[NormalizedRequirement]


class PriceInfo(ContractModel):
    status: PriceStatus
    currency: Currency | None
    unit_price_e4: UnitPriceE4 | None
    valid_to: date | None

    @model_validator(mode="after")
    def _missing_means_empty(self) -> Self:
        known = self.status is not PriceStatus.MISSING
        if known != (self.currency is not None) or known != (self.unit_price_e4 is not None):
            raise ValueError("moneda y precio van juntos, y faltan solo con estado MISSING")
        if self.status is PriceStatus.EXPIRED and self.valid_to is None:
            raise ValueError("un precio vencido debe indicar cuándo venció")
        return self


class StockInfo(ContractModel):
    status: StockStatus
    quantity_e3: Annotated[int, Field(ge=0)] | None
    as_of: Timestamp | None

    @model_validator(mode="after")
    def _unknown_means_empty(self) -> Self:
        known = self.status is not StockStatus.UNKNOWN
        if known != (self.quantity_e3 is not None) or known != (self.as_of is not None):
            raise ValueError("cantidad y fecha van juntas, y faltan solo con estado UNKNOWN")
        return self


class Candidate(ContractModel):
    product_id: Id
    sku: Text
    description: Text
    uom: Uom
    attributes: dict[AttributeCode, Text]
    price: PriceInfo
    stock: StockInfo
    is_synthetic: bool


class SearchInfo(ContractModel):
    strategy: SearchStrategy
    filters: dict[Text, Text]
    limit: Id
    truncated: bool


class CandidateSet(Envelope):
    contract: Literal["CandidateSet"] = "CandidateSet"
    line_id: Id
    search: SearchInfo
    candidates: list[Candidate]


class AttributeCheck(ContractModel):
    attribute_code: AttributeCode
    criticality: Criticality
    requested: Text | None
    offered: Text | None
    result: CheckResult
    equivalence_id: Id | None

    @model_validator(mode="after")
    def _result_is_supported(self) -> Self:
        has_gap = self.requested is None or self.offered is None
        if has_gap != (self.result is CheckResult.UNKNOWN):
            raise ValueError("el resultado es UNKNOWN si, y solo si, falta un valor")
        if self.result is CheckResult.MATCH and self.requested != self.offered:
            raise ValueError("MATCH exige valores idénticos")
        if self.result is CheckResult.EQUIVALENT and self.equivalence_id is None:
            raise ValueError("EQUIVALENT exige la equivalencia aprobada que lo sustenta")
        return self


class CandidateResult(ContractModel):
    product_id: Id
    verdict: Verdict
    rank: Id
    checks: Annotated[list[AttributeCheck], Field(min_length=1)]
    reasons: list[Text]

    @model_validator(mode="after")
    def _exact_means_all_match(self) -> Self:
        """Segunda barrera contra falsos exactos, independiente del motor."""
        if self.verdict is Verdict.EXACT and any(
            check.result is not CheckResult.MATCH
            for check in self.checks
            if check.criticality is not Criticality.INFORMATIVE
        ):
            raise ValueError("EXACT exige MATCH en todo atributo crítico o controlado")
        return self


class RaisedException(ContractModel):
    code: ExceptionCode
    is_blocking: bool
    owner_role: Role


class CompatibilityReport(Envelope):
    contract: Literal["CompatibilityReport"] = "CompatibilityReport"
    line_id: Id
    engine_version: Text
    results: list[CandidateResult]
    exceptions: list[RaisedException]
