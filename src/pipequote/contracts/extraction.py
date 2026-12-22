"""Contrato de extracción (M03).

`ExtractionPayload` es lo único que produce el modelo de IA. Por diseño no tiene ningún campo
para precios, descuentos aplicables, aprobaciones ni confianza declarada.
"""

from typing import Literal, Self

from pydantic import model_validator

from pipequote.contracts.base import ContractModel, Envelope, Id, Text
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    RequirementKind,
    RequirementNature,
    ScopeType,
)


class Evidence(ContractModel):
    block_id: Text
    quote: Text


class CitedValue(ContractModel):
    value: Text
    evidence: Evidence


class ExtractedAttribute(ContractModel):
    code: AttributeCode
    value_raw: Text
    evidence: Evidence


class ExtractedItem(ContractModel):
    item_ref: Text
    category: Category | None
    description_raw: Text
    quantity_raw: CitedValue | None
    uom_raw: CitedValue | None
    attributes: list[ExtractedAttribute]


class RequirementScope(ContractModel):
    type: ScopeType
    categories: list[Category]
    item_refs: list[Text]

    @model_validator(mode="after")
    def _lists_match_type(self) -> Self:
        if bool(self.categories) != (self.type is ScopeType.CATEGORY):
            raise ValueError("`categories` se usa solo, y siempre, con el alcance CATEGORY")
        if bool(self.item_refs) != (self.type is ScopeType.ITEMS):
            raise ValueError("`item_refs` se usa solo, y siempre, con el alcance ITEMS")
        return self


class ExtractedRequirement(ContractModel):
    requirement_ref: Text
    nature: RequirementNature
    kind: RequirementKind
    value_raw: Text
    scope: RequirementScope
    evidence: Evidence


class ExtractionPayload(ContractModel):
    items: list[ExtractedItem]
    requirements: list[ExtractedRequirement]
    unparsed_fragments: list[Evidence]

    @model_validator(mode="after")
    def _references_resolve(self) -> Self:
        refs = [item.item_ref for item in self.items]
        if len(refs) != len(set(refs)):
            raise ValueError("item_ref repetido")
        unknown = {
            ref for req in self.requirements for ref in req.scope.item_refs if ref not in refs
        }
        if unknown:
            raise ValueError(f"el alcance cita partidas inexistentes: {sorted(unknown)}")
        return self


class ExtractionResult(Envelope, ExtractionPayload):
    contract: Literal["ExtractionResult"] = "ExtractionResult"
    request_id: Id
