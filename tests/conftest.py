"""Utilidades compartidas. Los documentos de `docs/` son la referencia de varias pruebas."""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.seed import seed

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def documented_examples() -> dict[str, dict[str, Any]]:
    """Ejemplos JSON de docs/04, por nombre de contrato."""
    text = (ROOT / "docs/04-contratos-json.md").read_text(encoding="utf-8")
    examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, re.S)]
    return {example["contract"]: example for example in examples}


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    """Base en memoria con todas las migraciones aplicadas."""
    with closing(connect(":memory:")) as connection:
        migrate(connection)
        yield connection


@pytest.fixture(scope="session")
def _seeded_template() -> Iterator[sqlite3.Connection]:
    with closing(connect(":memory:")) as connection:
        migrate(connection)
        seed(connection, ROOT / "data")
        yield connection


@pytest.fixture
def catalog_db(_seeded_template: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Copia propia de la base de demostración; cada prueba puede modificarla."""
    with closing(connect(":memory:")) as connection:
        _seeded_template.backup(connection)
        yield connection
