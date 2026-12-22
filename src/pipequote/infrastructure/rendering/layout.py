"""Textos que comparten el XLSX y el PDF, para que digan exactamente lo mismo."""

from dataclasses import dataclass

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import Uom
from pipequote.domain.display import UOM_LABELS, show_percent

COLUMNS = (
    "Ítem",
    "Lo que pidió el cliente",
    "Lo que ofrecemos",
    "Cantidad",
    "Und.",
    "P. unitario",
    "Dcto.",
    "Importe",
)
NOT_QUOTED = "No cotizado"
SYNTHETIC_NOTICE = "Documento de demostración. Cliente, productos, precios y marcas son ficticios."
CONDITIONS = (
    "Precios unitarios sin IGV.",
    "La comparación técnica se limita a los atributos indicados. No evalúa presión, temperatura "
    "ni fluido: la selección final corresponde al responsable técnico del proyecto.",
    "La tasa de IGV es referencial; la definitiva corresponde a la fecha del comprobante de pago. "
    "No se consideran exoneraciones, detracciones ni retenciones.",
)


@dataclass(frozen=True)
class Total:
    label: str
    amount_minor: int
    is_final: bool = False


def uom_label(uom: Uom | None) -> str:
    return UOM_LABELS[uom] if uom else ""


def issuer_lines(quote: PricedQuote) -> list[str]:
    """Lo que va bajo el nombre de la empresa que cotiza."""
    issuer = quote.issuer
    if issuer is None:
        return []
    tax_id = f"RUC {issuer.tax_id}" if issuer.tax_id else None
    return [text for text in (tax_id, issuer.address, issuer.contact) if text]


def header_rows(quote: PricedQuote) -> list[tuple[str, str]]:
    return [
        ("Cliente", quote.customer_name or "Por identificar"),
        ("Fecha de emisión", quote.issue_date.strftime("%d/%m/%Y")),
        ("Válida hasta", quote.valid_until.strftime("%d/%m/%Y")),
        ("Moneda", quote.currency.value),
    ]


def total_rows(quote: PricedQuote) -> list[Total]:
    tax = quote.tax
    rows = [Total("Subtotal", quote.subtotal_minor)]
    if quote.global_discount_bp:
        label = f"Descuento global {show_percent(quote.global_discount_bp)}"
        rows.append(Total(label, -quote.global_discount_minor))
        rows.append(Total("Base imponible", quote.taxable_minor))
    rows.append(Total(f"IGV {show_percent(tax.igv_bp + tax.ipm_bp)}", tax.tax_minor))
    rows.append(Total(f"TOTAL {quote.currency}", quote.total_minor, is_final=True))
    return rows


def tax_note(quote: PricedQuote) -> str:
    tax = quote.tax
    return f"El IGV incluye {show_percent(tax.ipm_bp)} de Impuesto de Promoción Municipal."
