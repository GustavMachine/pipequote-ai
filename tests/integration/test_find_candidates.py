import sqlite3
from datetime import UTC, date, datetime
from typing import Any

import pytest

from pipequote.contracts import CandidateSet
from pipequote.contracts.enums import Category, Currency, PriceStatus, StockStatus
from pipequote.contracts.matching import Candidate
from pipequote.infrastructure.db.catalog import find_candidates

DEMO_DATE = date(2026, 12, 18)
FLANGE = "DEMO-FLANGE-WN-4-150-RF-S40-A105"
PIPE = "DEMO-PIPE-4-S40-A106B"


def search(db: sqlite3.Connection, category: Category, size: str, **options: Any) -> CandidateSet:
    defaults: dict[str, Any] = {"line_id": 1, "on_date": DEMO_DATE, "currency": Currency.USD}
    return find_candidates(db, category=category, size=size, **{**defaults, **options})


def skus(result: CandidateSet) -> set[str]:
    return {candidate.sku for candidate in result.candidates}


def pick(db: sqlite3.Connection, sku: str, **options: Any) -> Candidate:
    """Candidato del SKU indicado, buscado por su propia familia y diámetro."""
    row = db.execute(
        """
        SELECT category_code, value FROM product JOIN product_attribute USING (product_id)
        WHERE sku = ? AND attribute_code = 'nps'
        """,
        (sku,),
    ).fetchone()
    result = search(db, Category(row["category_code"]), row["value"], **options)
    return next(candidate for candidate in result.candidates if candidate.sku == sku)


@pytest.mark.parametrize(
    ("category", "size", "expected"),
    [
        (Category.VALVE, "NPS:4", "DEMO-VALVE-GATE-4-150-A216WCB"),
        (Category.FLANGE, "NPS:4", FLANGE),
        (Category.PIPE, "NPS:4", PIPE),
        (Category.ELBOW, "NPS:1-1/2", "DEMO-ELBOW-90-LR-1-1_2-S40-A234WPB"),
        (Category.TEE, "NPS:6", "DEMO-TEE-REDUCING-6-4-S40-A234WPB"),
        (Category.REDUCER, "NPS:6", "DEMO-REDUCER-ECCENTRIC-6-4-S40-A234WPB"),
    ],
)
def test_expected_product_is_found(
    catalog_db: sqlite3.Connection, category: Category, size: str, expected: str
) -> None:
    assert expected in skus(search(catalog_db, category, size))


def test_every_active_product_is_reachable(catalog_db: sqlite3.Connection) -> None:
    pairs = catalog_db.execute(
        """
        SELECT DISTINCT category_code, value
        FROM product JOIN product_attribute USING (product_id) WHERE attribute_code = 'nps'
        """
    ).fetchall()
    found: set[str] = set()
    for category, size in pairs:
        result = search(catalog_db, Category(category), size)
        assert not result.search.truncated
        assert {candidate.attributes["nps"] for candidate in result.candidates} == {size}
        found |= skus(result)
    assert found == {row[0] for row in catalog_db.execute("SELECT sku FROM product")}


def test_metric_size_widens_the_search_without_hiding_the_request(
    catalog_db: sqlite3.Connection,
) -> None:
    """Escenario S03: DN 100 encuentra las NPS 4, pero queda constancia de lo que se pidió."""
    metric = search(catalog_db, Category.FLANGE, "DN:100")
    assert skus(metric) == skus(search(catalog_db, Category.FLANGE, "NPS:4"))
    assert metric.search.filters["nps"] == "DN:100"


@pytest.mark.parametrize("size", ["NPS:7", "DN:90", "4", "NPS:4' OR '1'='1"])
def test_unknown_size_finds_nothing(catalog_db: sqlite3.Connection, size: str) -> None:
    assert search(catalog_db, Category.PIPE, size).candidates == []


def test_inactive_products_are_hidden(catalog_db: sqlite3.Connection) -> None:
    catalog_db.execute("UPDATE product SET is_active = 0 WHERE sku = ?", (PIPE,))
    assert PIPE not in skus(search(catalog_db, Category.PIPE, "NPS:4"))


def test_incomplete_result_is_declared(catalog_db: sqlite3.Connection) -> None:
    total = len(search(catalog_db, Category.PIPE, "NPS:4").candidates)
    assert search(catalog_db, Category.PIPE, "NPS:4", limit=total).search.truncated is False
    partial = search(catalog_db, Category.PIPE, "NPS:4", limit=total - 1)
    assert partial.search.truncated is True
    assert len(partial.candidates) == total - 1


def test_brand_is_available_for_comparison(catalog_db: sqlite3.Connection) -> None:
    assert pick(catalog_db, PIPE).attributes["brand"].endswith("Demo")


# Precios ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("on_date", "status"),
    [
        (date(2026, 11, 30), PriceStatus.MISSING),  # un precio futuro no es un precio
        (date(2026, 12, 1), PriceStatus.VALID),
        (date(2027, 1, 31), PriceStatus.VALID),
        (date(2027, 2, 1), PriceStatus.EXPIRED),
    ],
)
def test_price_validity_includes_both_limits(
    catalog_db: sqlite3.Connection, on_date: date, status: PriceStatus
) -> None:
    assert pick(catalog_db, PIPE, on_date=on_date).price.status is status


def add_price(db: sqlite3.Connection, sku: str, currency: str, amount: int, *dates: str) -> None:
    db.execute(
        """
        INSERT INTO price (product_id, currency, unit_price_e4, valid_from, valid_to, source_label)
        SELECT product_id, ?, ?, ?, ?, 'prueba' FROM product WHERE sku = ?
        """,
        (currency, amount, *dates, sku),
    )


def test_valid_price_wins_over_expired_one(catalog_db: sqlite3.Connection) -> None:
    add_price(catalog_db, PIPE, "USD", 999, "2026-01-01", "2026-11-30")
    assert pick(catalog_db, PIPE).price.unit_price_e4 == 247_500


def test_valid_price_wins_over_requested_currency(catalog_db: sqlite3.Connection) -> None:
    """Un precio vigente en otra moneda es más útil que uno vencido en la pedida."""
    add_price(catalog_db, PIPE, "PEN", 999, "2026-01-01", "2026-11-30")
    price = pick(catalog_db, PIPE, currency=Currency.PEN).price
    assert (price.status, price.currency) == (PriceStatus.VALID, Currency.USD)


def test_requested_currency_is_preferred(catalog_db: sqlite3.Connection) -> None:
    add_price(catalog_db, PIPE, "PEN", 915_750, "2026-12-01", "2027-01-31")
    assert pick(catalog_db, PIPE, currency=Currency.PEN).price.currency is Currency.PEN
    assert pick(catalog_db, PIPE, currency=Currency.USD).price.currency is Currency.USD


def test_missing_price_is_not_zero(catalog_db: sqlite3.Connection) -> None:
    catalog_db.execute(
        "DELETE FROM price WHERE product_id = (SELECT product_id FROM product WHERE sku = ?)",
        (PIPE,),
    )
    price = pick(catalog_db, PIPE).price
    assert (price.status, price.unit_price_e4) == (PriceStatus.MISSING, None)


# Stock ------------------------------------------------------------------------------------------


def set_stock(db: sqlite3.Connection, sku: str, rows: list[tuple[str, int, str]]) -> None:
    product_id = db.execute("SELECT product_id FROM product WHERE sku = ?", (sku,)).fetchone()[0]
    db.execute("DELETE FROM stock WHERE product_id = ?", (product_id,))
    db.executemany("INSERT INTO stock VALUES (?, ?, ?, ?)", [(product_id, *row) for row in rows])


def test_absent_stock_is_unknown_and_zero_is_zero(catalog_db: sqlite3.Connection) -> None:
    set_stock(catalog_db, PIPE, [])
    assert pick(catalog_db, PIPE).stock.status is StockStatus.UNKNOWN
    set_stock(catalog_db, PIPE, [("A", 0, "2026-12-17T00:00:00Z")])
    stock = pick(catalog_db, PIPE).stock
    assert (stock.status, stock.quantity_e3) == (StockStatus.KNOWN, 0)


def test_stock_adds_warehouses_and_keeps_the_oldest_date(catalog_db: sqlite3.Connection) -> None:
    set_stock(
        catalog_db,
        PIPE,
        [("A", 5000, "2026-12-17T00:00:00Z"), ("B", 7000, "2026-12-01T00:00:00Z")],
    )
    stock = pick(catalog_db, PIPE).stock
    assert stock.quantity_e3 == 12_000
    assert stock.as_of == datetime(2026, 12, 1, tzinfo=UTC)
    assert stock.status is StockStatus.STALE


@pytest.mark.parametrize(
    ("as_of", "status"),
    [
        ("2026-12-11T00:00:00Z", StockStatus.KNOWN),
        ("2026-12-10T23:59:59Z", StockStatus.STALE),
    ],
)
def test_stock_age_limit(catalog_db: sqlite3.Connection, as_of: str, status: StockStatus) -> None:
    set_stock(catalog_db, PIPE, [("A", 1000, as_of)])
    assert pick(catalog_db, PIPE).stock.status is status
