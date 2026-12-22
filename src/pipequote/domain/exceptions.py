"""Catálogo de excepciones: qué bloquea y a quién le toca (docs/07, §2)."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from pipequote.contracts.enums import ExceptionCode, Role


@dataclass(frozen=True)
class Policy:
    label: str
    owner: Role
    is_blocking: bool = True


CATALOG: Mapping[ExceptionCode, Policy] = {
    ExceptionCode.DOC_UNREADABLE: Policy("archivo ilegible", Role.SALES),
    ExceptionCode.PAGE_WITHOUT_TEXT: Policy("página sin texto", Role.SALES),
    ExceptionCode.FORMULA_WITHOUT_VALUE: Policy("fórmula sin resultado", Role.SALES),
    ExceptionCode.EXTRACTION_INVALID: Policy("extracción no válida", Role.SALES),
    ExceptionCode.EVIDENCE_NOT_FOUND: Policy("dato sin respaldo", Role.SALES),
    ExceptionCode.UNREFERENCED_ROW: Policy("texto sin interpretar", Role.SALES),
    ExceptionCode.SOURCE_CONFLICT: Policy("datos contradictorios", Role.SALES),
    ExceptionCode.MISSING_ATTRIBUTE: Policy("faltan datos", Role.SALES),
    ExceptionCode.NO_CANDIDATE: Policy("sin producto en catálogo", Role.SALES),
    ExceptionCode.MULTIPLE_EXACT: Policy("varios productos posibles", Role.SALES),
    ExceptionCode.TECHNICAL_REVIEW: Policy("revisión técnica", Role.TECHNICAL),
    ExceptionCode.REQUIREMENT_UNMET: Policy("requisito por confirmar", Role.TECHNICAL),
    ExceptionCode.UOM_MISMATCH: Policy("unidad distinta a la de venta", Role.SALES),
    ExceptionCode.NO_PRICE: Policy("sin precio", Role.SALES),
    ExceptionCode.PRICE_EXPIRED: Policy("precio vencido", Role.SALES),
    ExceptionCode.CURRENCY_MISMATCH: Policy("precio en otra moneda", Role.SALES),
    ExceptionCode.DISCOUNT_OVER_LIMIT: Policy("descuento por autorizar", Role.APPROVER),
    ExceptionCode.STOCK_UNKNOWN: Policy(
        "disponibilidad por confirmar", Role.SALES, is_blocking=False
    ),
    ExceptionCode.STOCK_INSUFFICIENT: Policy("sujeto a reposición", Role.SALES, is_blocking=False),
    ExceptionCode.SUSPICIOUS_CONTENT: Policy("texto sospechoso", Role.SALES, is_blocking=False),
    ExceptionCode.DOCUMENT_NOTICE: Policy(
        "contenido oculto o sin leer", Role.SALES, is_blocking=False
    ),
}


@dataclass(frozen=True)
class Finding:
    """Algo que debe resolver o conocer una persona. `detail` ayuda a resolverlo."""

    code: ExceptionCode
    detail: Mapping[str, object] = field(default_factory=dict)

    @property
    def is_blocking(self) -> bool:
        return CATALOG[self.code].is_blocking

    @property
    def label(self) -> str:
        return CATALOG[self.code].label

    @property
    def owner(self) -> Role:
        return CATALOG[self.code].owner
