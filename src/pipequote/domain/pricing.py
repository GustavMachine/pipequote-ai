"""Cálculo de importes con enteros (M08, docs/07, §5).

Un entero no acumula errores de representación. El único redondeo está en `divide_half_up`.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import Currency, PriceOrigin, QuoteLineStatus, Uom
from pipequote.contracts.quoting import Issuer, PricedLine, TaxBreakdown

_FULL_BP = 10_000
# cantidad en milésimos por precio en diezmilésimos, llevado a centésimos
_GROSS_SCALE = 100_000


@dataclass(frozen=True)
class TaxRate:
    tax_rate_id: int
    igv_bp: int
    ipm_bp: int
    valid_from: date
    valid_to: date | None


@dataclass(frozen=True)
class QuotedInput:
    line_id: int
    line_no: int
    description: str
    quantity_e3: int
    uom: Uom
    unit_price_e4: int
    price_origin: PriceOrigin
    discount_bp: int = 0
    note: str | None = None
    customer_description: str | None = None


@dataclass(frozen=True)
class NotQuotedInput:
    line_id: int
    line_no: int
    description: str
    quantity_e3: int | None
    uom: Uom | None
    note: str
    customer_description: str | None = None


@dataclass(frozen=True)
class QuoteHeader:
    quote_number: str
    quote_version: int
    customer_name: str | None
    currency: Currency
    issue_date: date
    valid_until: date
    global_discount_bp: int
    is_synthetic: bool
    issuer: Issuer | None = None


def divide_half_up(numerator: int, denominator: int) -> int:
    """Cociente redondeado al entero más cercano; la mitad exacta sube."""
    if numerator < 0 or denominator <= 0:
        raise ValueError("solo admite importes no negativos")
    return (2 * numerator + denominator) // (2 * denominator)


def select_tax_rate(rates: Iterable[TaxRate], issue_date: date) -> TaxRate:
    """Tasa vigente en la fecha de emisión. Sin una única tasa vigente no se calcula."""
    valid = [
        rate
        for rate in rates
        if rate.valid_from <= issue_date and (rate.valid_to is None or issue_date <= rate.valid_to)
    ]
    if len(valid) != 1:
        raise ValueError(
            f"hay {len(valid)} tasas de impuesto vigentes el {issue_date}; debe haber 1"
        )
    return valid[0]


def calculate_tax(taxable_minor: int, igv_bp: int, ipm_bp: int) -> TaxBreakdown:
    """El total se redondea una sola vez; el IGV es la diferencia, para que las partes sumen."""
    tax = divide_half_up(taxable_minor * (igv_bp + ipm_bp), _FULL_BP)
    ipm = divide_half_up(taxable_minor * ipm_bp, _FULL_BP)
    return TaxBreakdown(
        igv_bp=igv_bp, ipm_bp=ipm_bp, tax_minor=tax, ipm_minor=ipm, igv_minor=tax - ipm
    )


def calculate_quote(
    header: QuoteHeader, lines: Sequence[QuotedInput | NotQuotedInput], rate: TaxRate
) -> PricedQuote:
    priced = [_price_line(line) for line in lines]
    subtotal = sum(line.net_minor or 0 for line in priced)
    discount = divide_half_up(subtotal * header.global_discount_bp, _FULL_BP)
    taxable = subtotal - discount
    tax = calculate_tax(taxable, rate.igv_bp, rate.ipm_bp)
    return PricedQuote(
        quote_number=header.quote_number,
        quote_version=header.quote_version,
        issuer=header.issuer,
        customer_name=header.customer_name,
        currency=header.currency,
        issue_date=header.issue_date,
        valid_until=header.valid_until,
        lines=priced,
        subtotal_minor=subtotal,
        global_discount_bp=header.global_discount_bp,
        global_discount_minor=discount,
        taxable_minor=taxable,
        tax=tax,
        total_minor=taxable + tax.tax_minor,
        is_synthetic=header.is_synthetic,
    )


def _price_line(line: QuotedInput | NotQuotedInput) -> PricedLine:
    if isinstance(line, NotQuotedInput):
        return PricedLine(
            line_id=line.line_id,
            line_no=line.line_no,
            status=QuoteLineStatus.NOT_QUOTED,
            description=line.description,
            quantity_e3=line.quantity_e3,
            uom=line.uom,
            unit_price_e4=None,
            price_origin=None,
            gross_minor=None,
            discount_bp=0,
            discount_minor=None,
            net_minor=None,
            note=line.note,
            customer_description=line.customer_description,
        )
    gross = divide_half_up(line.quantity_e3 * line.unit_price_e4, _GROSS_SCALE)
    discount = divide_half_up(gross * line.discount_bp, _FULL_BP)
    return PricedLine(
        line_id=line.line_id,
        line_no=line.line_no,
        status=QuoteLineStatus.QUOTED,
        description=line.description,
        quantity_e3=line.quantity_e3,
        uom=line.uom,
        unit_price_e4=line.unit_price_e4,
        price_origin=line.price_origin,
        gross_minor=gross,
        discount_bp=line.discount_bp,
        discount_minor=discount,
        net_minor=gross - discount,
        note=line.note,
        customer_description=line.customer_description,
    )
