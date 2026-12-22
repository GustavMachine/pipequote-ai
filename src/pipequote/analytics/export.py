"""Exporta la base a CSV con forma de estrella, sin textos de clientes."""

import csv
import io
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path

from pipequote.contracts.enums import Role
from pipequote.domain.exceptions import CATALOG

FACTS = ("fact_request", "fact_line", "fact_exception", "fact_quote", "fact_llm_call")
_QUERIES = Path(__file__).parent / "queries"
_ROLES = {
    Role.SALES: "Ejecutivo comercial",
    Role.TECHNICAL: "Técnico",
    Role.APPROVER: "Aprobador",
}

type _Table = tuple[Sequence[str], list[tuple[object, ...]]]


def export_tables(connection: sqlite3.Connection) -> dict[str, str]:
    """Contenido de cada CSV, por nombre de archivo. Todo se lee en un mismo instante."""
    connection.execute("BEGIN")
    try:
        tables = {
            name: _query(connection, name) for name in (*FACTS, "dim_customer", "dim_category")
        }
        tables["control"] = _query(connection, "control")
    finally:
        connection.rollback()
    tables["dim_exception"] = _exceptions()
    tables["dim_date"] = _dates(tables)
    return {f"{name}.csv": _csv(*table) for name, table in tables.items()}


def _query(connection: sqlite3.Connection, name: str) -> _Table:
    cursor = connection.execute((_QUERIES / f"{name}.sql").read_text(encoding="utf-8"))
    header = [column[0] for column in cursor.description]
    rows = [
        tuple(
            _decimal(value) if column.endswith("_minor") else value
            for column, value in zip(header, row, strict=True)
        )
        for row in cursor
    ]
    return [column.removesuffix("_minor") for column in header], rows


def _decimal(cents: int) -> str:
    """Centésimos → texto con dos decimales, sin pasar por un número binario. Nunca es negativo."""
    return f"{cents // 100}.{cents % 100:02d}"


def _exceptions() -> _Table:
    rows: list[tuple[object, ...]] = [
        (code, policy.label.capitalize(), _ROLES[policy.owner], int(policy.is_blocking))
        for code, policy in CATALOG.items()
    ]
    return ("exception_code", "name", "owner", "is_blocking"), rows


def _dates(tables: Mapping[str, _Table]) -> _Table:
    """Un calendario sin huecos que cubre todos los hechos."""
    days = {
        date.fromisoformat(str(value))
        for header, rows in tables.values()
        for position, name in enumerate(header)
        if name.endswith("_date")
        for value in (row[position] for row in rows)
        if value is not None
    }
    first = min(days, default=date.min)
    span = range((max(days) - first).days + 1) if days else range(0)
    rows: list[tuple[object, ...]] = []
    for day in (first + timedelta(days=offset) for offset in span):
        monday = day - timedelta(days=day.weekday())
        rows.append((day.isoformat(), monday.isoformat()))
    return ("date", "week_start"), rows


def _csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()
