import ast
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import Currency, PriceOrigin, QuoteLineStatus, Uom
from pipequote.domain.pricing import (
    NotQuotedInput,
    QuotedInput,
    QuoteHeader,
    TaxRate,
    calculate_quote,
    calculate_tax,
    divide_half_up,
    select_tax_rate,
)

RATES = [
    TaxRate(1, 1550, 250, date(2026, 1, 1), date(2026, 12, 31)),
    TaxRate(2, 1500, 300, date(2027, 1, 1), date(2027, 12, 31)),
]
HEADER = QuoteHeader(
    quote_number="DEMO-2026-0001",
    quote_version=1,
    customer_name=None,
    currency=Currency.USD,
    issue_date=date(2026, 12, 18),
    valid_until=date(2026, 12, 28),
    global_discount_bp=0,
    is_synthetic=True,
)
LINE = QuotedInput(1, 1, "Brida", 1000, Uom.EA, 10_000, PriceOrigin.PRICE_LIST)


def test_documented_example_is_reproduced(documented_examples: dict[str, dict[str, Any]]) -> None:
    """Parte solo de cantidades, precios y descuentos: todo importe se vuelve a calcular."""
    documented = PricedQuote.model_validate_json(json.dumps(documented_examples["PricedQuote"]))
    lines: list[QuotedInput | NotQuotedInput] = []
    for line in documented.lines:
        common = (line.line_id, line.line_no, line.description)
        if line.status is QuoteLineStatus.NOT_QUOTED:
            lines.append(
                NotQuotedInput(
                    *common,
                    line.quantity_e3,
                    line.uom,
                    line.note or "",
                    line.customer_description,
                )
            )
            continue
        assert line.quantity_e3
        assert line.uom
        assert line.unit_price_e4
        assert line.price_origin
        lines.append(
            QuotedInput(
                *common,
                line.quantity_e3,
                line.uom,
                line.unit_price_e4,
                line.price_origin,
                line.discount_bp,
                line.note,
                line.customer_description,
            )
        )
    header = replace(HEADER, customer_name=documented.customer_name, global_discount_bp=200)
    quote = calculate_quote(header, lines, select_tax_rate(RATES, documented.issue_date))
    assert quote == documented
    assert quote.total_minor == 289417


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"), [(5, 10, 1), (4, 10, 0), (15, 10, 2), (25, 10, 3)]
)
def test_exact_half_rounds_up(numerator: int, denominator: int, expected: int) -> None:
    assert divide_half_up(numerator, denominator) == expected


@pytest.mark.parametrize(
    ("quantity_e3", "price_e4", "discount_bp", "gross", "net"),
    [
        (1500, 10_050, 0, 151, 151),  # 1.5 × 1.0050 = 1.5075
        (1000, 50, 0, 1, 1),  # medio céntimo exacto
        (12_500, 247_500, 0, 30_938, 30_938),  # 12.5 m × 24.75 = 309.375
        (1000, 1_000_000, 10_000, 10_000, 0),  # 100 % de descuento
        (1000, 1_000_000, 333, 10_000, 9_667),
    ],
)
def test_line_amounts(
    quantity_e3: int, price_e4: int, discount_bp: int, gross: int, net: int
) -> None:
    line = replace(LINE, quantity_e3=quantity_e3, unit_price_e4=price_e4, discount_bp=discount_bp)
    [priced] = calculate_quote(HEADER, [line], RATES[0]).lines
    assert (priced.gross_minor, priced.net_minor) == (gross, net)


def test_discounts_are_successive_not_added() -> None:
    line = replace(LINE, unit_price_e4=10_000_000, discount_bp=1000)
    quote = calculate_quote(replace(HEADER, global_discount_bp=1000), [line], RATES[0])
    assert quote.taxable_minor == 81_000  # 1000 × 0.9 × 0.9, no 1000 × 0.8


def test_new_year_changes_breakdown_but_not_total() -> None:
    old = calculate_quote(HEADER, [LINE], select_tax_rate(RATES, date(2026, 12, 31)))
    new = calculate_quote(HEADER, [LINE], select_tax_rate(RATES, date(2027, 1, 1)))
    assert old.total_minor == new.total_minor
    assert (old.tax.ipm_bp, new.tax.ipm_bp) == (250, 300)


def test_date_without_a_single_rate_stops() -> None:
    with pytest.raises(ValueError, match="hay 0 tasas"):
        select_tax_rate(RATES, date(2028, 1, 1))
    with pytest.raises(ValueError, match="hay 2 tasas"):
        select_tax_rate([*RATES, RATES[0]], date(2026, 6, 1))


@given(st.integers(0, 10**12), st.integers(0, 10_000), st.integers(0, 5000))
def test_tax_parts_always_add_up(taxable: int, igv_bp: int, ipm_bp: int) -> None:
    igv_bp = min(igv_bp, 10_000 - ipm_bp)
    tax = calculate_tax(taxable, igv_bp, ipm_bp)
    assert tax.igv_minor + tax.ipm_minor == tax.tax_minor
    assert abs(tax.tax_minor * 10_000 - taxable * (igv_bp + ipm_bp)) <= 5000


LINES = st.lists(
    st.builds(
        replace,
        st.just(LINE),
        quantity_e3=st.integers(1, 10**7),
        unit_price_e4=st.integers(1, 10**9),
        discount_bp=st.integers(0, 10_000),
    ),
    min_size=1,
    max_size=8,
)


@given(LINES, st.integers(0, 10_000), st.randoms())
def test_total_does_not_depend_on_line_order(
    lines: list[QuotedInput], discount_bp: int, random: Any
) -> None:
    header = replace(HEADER, global_discount_bp=discount_bp)
    shuffled = list(lines)
    random.shuffle(shuffled)
    first = calculate_quote(header, lines, RATES[0])
    assert first.total_minor == calculate_quote(header, shuffled, RATES[0]).total_minor


def test_module_uses_only_integers(root: Path) -> None:
    tree = ast.parse((root / "src/pipequote/domain/pricing.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        assert not isinstance(node, ast.Div)
        assert not (isinstance(node, ast.Constant) and isinstance(node.value, float))
        assert not (isinstance(node, ast.Name) and node.id in {"float", "round"})
