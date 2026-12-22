"""Búsqueda de candidatos en el catálogo (M05)."""

import json
import sqlite3
from datetime import UTC, date, datetime, time, timedelta

from pipequote.contracts import CandidateSet
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    Currency,
    PriceStatus,
    SearchStrategy,
    StockStatus,
    Uom,
)
from pipequote.contracts.matching import Candidate, PriceInfo, SearchInfo, StockInfo
from pipequote.infrastructure.db.queries import load_query

DEFAULT_LIMIT = 50
DEFAULT_STOCK_MAX_AGE = timedelta(days=7)


def find_candidates(
    connection: sqlite3.Connection,
    *,
    line_id: int,
    category: Category,
    size: str,
    on_date: date,
    currency: Currency,
    limit: int = DEFAULT_LIMIT,
    stock_max_age: timedelta = DEFAULT_STOCK_MAX_AGE,
) -> CandidateSet:
    """Productos activos de la familia y el diámetro indicados.

    `on_date` es obligatorio: el resultado depende de la fecha de emisión, no del reloj del equipo.
    `size` es un valor canónico, `NPS:4` o `DN:100`. Si hay más candidatos que `limit`, el
    resultado lo declara en `search.truncated`.
    """
    if limit < 1:
        raise ValueError("limit debe ser mayor que cero")
    rows = connection.execute(
        load_query("find_candidates"),
        {
            "category": category.value,
            "size": size,
            "on_date": on_date.isoformat(),
            "currency": currency.value,
            "row_limit": limit + 1,  # una fila de más revela si el resultado está incompleto
        },
    ).fetchall()
    oldest_valid_stock = datetime.combine(on_date, time.min, UTC) - stock_max_age
    return CandidateSet(
        line_id=line_id,
        search=SearchInfo(
            strategy=SearchStrategy.ATTRIBUTES,
            filters={"category_code": category.value, "nps": size},
            limit=limit,
            truncated=len(rows) > limit,
        ),
        candidates=[_to_candidate(row, oldest_valid_stock) for row in rows[:limit]],
    )


def _to_candidate(row: sqlite3.Row, oldest_valid_stock: datetime) -> Candidate:
    attributes = {
        AttributeCode(code): value for code, value in json.loads(row["attributes_json"]).items()
    }
    if row["brand"] is not None:
        attributes[AttributeCode.BRAND] = row["brand"]
    return Candidate(
        product_id=row["product_id"],
        sku=row["sku"],
        description=row["description"],
        uom=Uom(row["uom"]),
        attributes=attributes,
        price=_price(row),
        stock=_stock(row, oldest_valid_stock),
        is_synthetic=bool(row["is_synthetic"]),
    )


def _price(row: sqlite3.Row) -> PriceInfo:
    if row["unit_price_e4"] is None:
        return PriceInfo(
            status=PriceStatus.MISSING, currency=None, unit_price_e4=None, valid_to=None
        )
    return PriceInfo(
        status=PriceStatus.VALID if row["is_valid"] else PriceStatus.EXPIRED,
        currency=Currency(row["currency"]),
        unit_price_e4=row["unit_price_e4"],
        valid_to=date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
    )


def _stock(row: sqlite3.Row, oldest_valid: datetime) -> StockInfo:
    if row["stock_as_of"] is None:
        return StockInfo(status=StockStatus.UNKNOWN, quantity_e3=None, as_of=None)
    as_of = datetime.fromisoformat(row["stock_as_of"])
    return StockInfo(
        status=StockStatus.KNOWN if as_of >= oldest_valid else StockStatus.STALE,
        quantity_e3=row["stock_e3"],
        as_of=as_of,
    )
