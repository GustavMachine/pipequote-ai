"""Crea una base lista para usar: migraciones, datos de referencia y catálogo ficticio."""

import argparse
import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.queries import load_query

# Orden de carga según las claves foráneas. Cada archivo se llama como su tabla.
REFERENCE_TABLES = (
    "category",
    "attribute_def",
    "category_attribute",
    "term_alias",
    "size_designation",
    "tax_rate",
)
SYNTHETIC_TABLES = (
    "app_user",
    "customer",
    "discount_policy",
    "service",
    "product",
    "price",
    "stock",
)


class SeedError(RuntimeError):
    """Los datos de origen no son coherentes o la base no está vacía."""


# Personas de una base propia. Sin política de descuentos inventada: el aprobador decide todos.
_OWN_PEOPLE = (("Comercial", "SALES"), ("Técnico", "TECHNICAL"), ("Aprobador", "APPROVER"))
_OWN_LIMITS = (("SALES", 0, 0), ("TECHNICAL", 0, 0), ("APPROVER", 10_000, 10_000))


def seed_own(connection: sqlite3.Connection, data_dir: Path) -> None:
    """Base para trabajar con datos propios: vocabulario técnico y roles, sin nada ficticio."""
    if connection.execute("SELECT EXISTS (SELECT 1 FROM category)").fetchone()[0]:
        raise SeedError("la base ya contiene datos; usa un archivo nuevo")
    with connection:
        for table in REFERENCE_TABLES:
            _load_table(connection, table, data_dir / "reference" / f"{table}.csv")
        connection.executemany(
            "INSERT INTO app_user (display_name, role, is_simulated) VALUES (?, ?, 1)", _OWN_PEOPLE
        )
        connection.executemany("INSERT INTO discount_policy VALUES (?, ?, ?)", _OWN_LIMITS)
        _verify(connection)


def seed(connection: sqlite3.Connection, data_dir: Path) -> dict[str, int]:
    """Carga todo en una transacción y devuelve las filas insertadas por tabla."""
    if connection.execute("SELECT EXISTS (SELECT 1 FROM category)").fetchone()[0]:
        raise SeedError("la base ya contiene datos; usa un archivo nuevo")
    counts = {}
    with connection:
        for folder, tables in (("reference", REFERENCE_TABLES), ("synthetic", SYNTHETIC_TABLES)):
            for table in tables:
                counts[table] = _load_table(connection, table, data_dir / folder / f"{table}.csv")
        _verify(connection)
    return counts


def _load_table(connection: sqlite3.Connection, table: str, path: Path) -> int:
    """Inserta un CSV. En `product`, las columnas que no son de la tabla son atributos."""
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        header = list(reader.fieldnames or [])
        rows = [{key: value or None for key, value in row.items()} for row in reader]

    known = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
    columns = [name for name in header if name in known]
    attributes = [name for name in header if name not in known]
    if attributes and table != "product":
        raise SeedError(f"{path.name}: columnas desconocidas {attributes}")

    # `table` sale de las constantes de este módulo y `columns` se comprobó contra el esquema.
    marks = ", ".join(f":{name}" for name in columns)
    statement = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})"  # noqa: S608
    for number, row in enumerate(rows, start=2):
        try:
            connection.execute(statement, {name: row[name] for name in columns})
            connection.executemany(
                "INSERT INTO product_attribute VALUES (?, ?, ?)",
                [(row["product_id"], name, row[name]) for name in attributes if row[name]],
            )
        except sqlite3.Error as error:
            raise SeedError(f"{path.name}, línea {number}: {error}") from error
    return len(rows)


def _verify(connection: sqlite3.Connection) -> None:
    """Comprobaciones entre filas que el esquema no puede expresar."""
    for query, problem in (
        ("validity_overlaps", "vigencias superpuestas"),
        ("unknown_catalog_values", "valores de catálogo fuera del vocabulario"),
    ):
        if rows := connection.execute(load_query(query)).fetchmany(5):
            raise SeedError(f"{problem}: {[tuple(row) for row in rows]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="archivo SQLite nuevo")
    parser.add_argument("--data", type=Path, default=Path("data"), help="carpeta de datos")
    args = parser.parse_args(argv)

    args.database.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(args.database)) as connection:
        migrate(connection)
        try:
            counts = seed(connection, args.data)
        except (SeedError, OSError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
    for table, count in counts.items():
        print(f"{table:20} {count:5}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
