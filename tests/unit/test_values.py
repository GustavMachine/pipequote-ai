import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipequote.contracts.enums import Uom
from pipequote.domain.normalization.values import parse_dn, parse_nps, parse_quantity_e3, parse_uom


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('4"', "NPS:4"),
        ("4”", "NPS:4"),
        ("4''", "NPS:4"),
        ("4 pulg.", "NPS:4"),
        ("4 PULGADAS", "NPS:4"),
        ("4in", "NPS:4"),
        ("NPS 4", "NPS:4"),
        ('Ø4"', "NPS:4"),
        ('1/2"', "NPS:1/2"),
        ('½"', "NPS:1/2"),
        ('1 1/2"', "NPS:1-1/2"),
        ('1-1/2"', "NPS:1-1/2"),
        ('1½"', "NPS:1-1/2"),
        ('1.5"', "NPS:1-1/2"),
        ('2,5"', "NPS:2-1/2"),
        ('10"', "NPS:10"),
        ('14"', "NPS:14"),
    ],
)
def test_inches_are_read(raw: str, expected: str) -> None:
    assert parse_nps(raw) == (expected, True)


@pytest.mark.parametrize("raw", ["4", "Ø 4", "1 1/2"])
def test_missing_unit_is_reported(raw: str) -> None:
    result = parse_nps(raw)
    assert result is not None
    assert result[1] is False


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "DN 100",
        "100 mm",
        '4" x 2"',
        "cuatro",
        '0"',
        '1/0"',
        '4.3"',
        '4 10/8"',
        '-4"',
        "nps",
        '"',
    ],
)
def test_unreadable_size_is_not_guessed(raw: str) -> None:
    assert parse_nps(raw) is None


def test_metric_designation() -> None:
    assert parse_dn("DN100") == parse_dn("dn 100") == "DN:100"
    assert parse_dn("100") is None
    assert parse_dn("DN 0") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12", 12_000),
        (" 60 ", 60_000),
        ("12.5", 12_500),
        ("12,5", 12_500),
        ("0.500", 500),
        ("0,125", 125),
        ("1500", 1_500_000),
        ("1,200.50", 1_200_500),
        ("1.200,50", 1_200_500),
        ("1.200.000", 1_200_000_000),
        ("1200.500", 1_200_500),
    ],
)
def test_quantity_with_a_single_reading(raw: str, expected: int) -> None:
    assert parse_quantity_e3(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "1.200",
        "1,200",
        "12.345,",
        "1.2.3",
        "1,200,50",
        "1.20,300.5",
        "0",
        "-5",
        "12 und",
        "",
        "1.2345",
    ],
)
def test_ambiguous_or_invalid_quantity_is_not_guessed(raw: str) -> None:
    """Escenario S07."""
    assert parse_quantity_e3(raw) is None


@given(st.integers(min_value=1, max_value=10**9))
def test_whole_quantities_round_trip(value: int) -> None:
    assert parse_quantity_e3(str(value)) == value * 1000


@given(st.text(max_size=20))
def test_readers_never_fail(raw: str) -> None:
    parse_nps(raw)
    parse_dn(raw)
    parse_uom(raw)
    quantity = parse_quantity_e3(raw)
    assert quantity is None or quantity > 0


def test_units() -> None:
    assert parse_uom("UND.") is Uom.EA
    assert parse_uom("Metros") is Uom.M
    assert parse_uom("m²") is Uom.M2
    assert parse_uom("tramos") is None
