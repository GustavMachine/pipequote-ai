"""Conexión SQLite con las garantías que el esquema da por supuestas."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def connect(path: Path | str) -> sqlite3.Connection:
    """Abre la base. Toda la aplicación debe usar esta función, no `sqlite3.connect`."""
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    # Sin esto, INSERT OR REPLACE eludiría los disparadores que impiden borrar.
    connection.execute("PRAGMA recursive_triggers = ON")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Todo o nada. Reserva la escritura desde el inicio: lo leído no cambia antes de escribir."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        connection.rollback()
        raise
    connection.commit()


def insert(connection: sqlite3.Connection, table: str, **values: object) -> int:
    """Inserta una fila y devuelve su identificador. Tabla y columnas son siempre literales."""
    columns, marks = ", ".join(values), ", ".join("?" * len(values))
    statement = f"INSERT INTO {table} ({columns}) VALUES ({marks})"  # noqa: S608
    return connection.execute(statement, tuple(values.values())).lastrowid or 0
