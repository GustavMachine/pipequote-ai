"""Contratos de revisión, cálculo y auditoría (M07, M08 y M10)."""

from datetime import date
from typing import Literal, Self

from pydantic import JsonValue, model_validator

from pipequote.contracts.base import (
    BasisPoints,
    ContractModel,
    Envelope,
    Id,
    Minor,
    QuantityE3,
    Text,
    Timestamp,
    UnitPriceE4,
)
from pipequote.contracts.enums import (
    ActorType,
    Currency,
    DecisionType,
    PriceOrigin,
    QuoteLineStatus,
    Uom,
)

_NEEDS_CANDIDATE = {
    DecisionType.SELECT_PRODUCT,
    DecisionType.ACCEPT_SUBSTITUTE,
    DecisionType.REJECT_CANDIDATE,
}


class ReviewDecision(Envelope):
    """Decisión de una persona. No existe un campo para atribuirla al sistema o al modelo."""

    contract: Literal["ReviewDecision"] = "ReviewDecision"
    request_id: Id
    line_id: Id
    decision_type: DecisionType
    candidate_id: Id | None
    unit_price_e4: UnitPriceE4 | None
    discount_bp: BasisPoints | None
    justification: Text
    resolves_exceptions: list[Id]
    decided_by: Id
    decided_at: Timestamp

    @model_validator(mode="after")
    def _fields_match_type(self) -> Self:
        expected = {
            "candidate_id": self.decision_type in _NEEDS_CANDIDATE,
            "unit_price_e4": self.decision_type is DecisionType.SET_PRICE,
            "discount_bp": self.decision_type is DecisionType.SET_DISCOUNT,
        }
        for field, required in expected.items():
            if (getattr(self, field) is not None) != required:
                verb = "requiere" if required else "no admite"
                raise ValueError(f"{self.decision_type} {verb} `{field}`")
        return self


class PricedLine(ContractModel):
    line_id: Id
    line_no: Id
    status: QuoteLineStatus
    description: Text
    customer_description: Text | None = None
    quantity_e3: QuantityE3 | None
    uom: Uom | None
    unit_price_e4: UnitPriceE4 | None
    price_origin: PriceOrigin | None
    gross_minor: Minor | None
    discount_bp: BasisPoints
    discount_minor: Minor | None
    net_minor: Minor | None
    note: Text | None

    @model_validator(mode="after")
    def _amounts_match_status(self) -> Self:
        gross, discount, net = self.gross_minor, self.discount_minor, self.net_minor
        pricing = (self.unit_price_e4, self.price_origin, gross, discount, net)
        if self.status is QuoteLineStatus.NOT_QUOTED:
            if any(value is not None for value in pricing) or self.discount_bp:
                raise ValueError("una línea no cotizada no lleva importes")
            if self.note is None:
                raise ValueError("una línea no cotizada debe explicar el motivo")
            return self
        if None in pricing or self.quantity_e3 is None or self.uom is None:
            raise ValueError("una línea cotizada exige cantidad, unidad, precio e importes")
        if gross is not None and discount is not None and net != gross - discount:
            raise ValueError("neto distinto de bruto menos descuento")
        return self


class TaxBreakdown(ContractModel):
    igv_bp: BasisPoints
    ipm_bp: BasisPoints
    tax_minor: Minor
    ipm_minor: Minor
    igv_minor: Minor

    @model_validator(mode="after")
    def _parts_add_up(self) -> Self:
        if self.igv_minor + self.ipm_minor != self.tax_minor:
            raise ValueError("IGV más IPM no coincide con el impuesto total")
        return self


class Issuer(ContractModel):
    """Empresa que cotiza, tal como figura en el documento."""

    name: Text
    tax_id: Text | None
    address: Text | None
    contact: Text | None


class PricedQuote(Envelope):
    """Comprueba que las sumas cuadren. Los redondeos son responsabilidad del cálculo (F3)."""

    contract: Literal["PricedQuote"] = "PricedQuote"
    quote_number: Text
    quote_version: Id
    issuer: Issuer | None
    customer_name: Text | None
    currency: Currency
    issue_date: date
    valid_until: date
    lines: list[PricedLine]
    subtotal_minor: Minor
    global_discount_bp: BasisPoints
    global_discount_minor: Minor
    taxable_minor: Minor
    tax: TaxBreakdown
    total_minor: Minor
    is_synthetic: bool

    @model_validator(mode="after")
    def _totals_add_up(self) -> Self:
        if self.valid_until < self.issue_date:
            raise ValueError("la oferta vence antes de emitirse")
        if self.subtotal_minor != sum(line.net_minor or 0 for line in self.lines):
            raise ValueError("el subtotal no es la suma de los netos")
        if self.taxable_minor != self.subtotal_minor - self.global_discount_minor:
            raise ValueError("base imponible distinta de subtotal menos descuento")
        if self.total_minor != self.taxable_minor + self.tax.tax_minor:
            raise ValueError("total distinto de base más impuesto")
        return self


class AuditEvent(Envelope):
    contract: Literal["AuditEvent"] = "AuditEvent"
    occurred_at: Timestamp
    actor_type: ActorType
    user_id: Id | None
    entity: Text
    entity_id: Text
    action: Text
    before: dict[str, JsonValue] | None
    after: dict[str, JsonValue] | None

    @model_validator(mode="after")
    def _user_is_identified(self) -> Self:
        if (self.actor_type is ActorType.USER) != (self.user_id is not None):
            raise ValueError("`user_id` se indica solo, y siempre, si el actor es una persona")
        return self
