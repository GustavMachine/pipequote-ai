"""Crea o actualiza la base aplicando los archivos SQL numerados, cada uno una sola vez."""

import argparse
import hashlib
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from pipequote.infrastructure.db.connection import connect

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_FILENAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """El historial de la base no concuerda con los archivos de migración."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        match = _FILENAME.match(path.name)
        if match is None:
            raise MigrationError(f"nombre de migración no válido: {path.name}")
        # read_text unifica los saltos de línea: la huella es igual en Windows y Linux.
        migrations.append(Migration(int(match[1]), path.name, path.read_text(encoding="utf-8")))
    versions = [migration.version for migration in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError(f"la numeración debe ser correlativa desde 0001: {versions}")
    return migrations


def migrate(connection: sqlite3.Connection, migrations: list[Migration] | None = None) -> list[str]:
    """Aplica lo pendiente y devuelve los nombres aplicados. Cada archivo es una transacción."""
    available = load_migrations() if migrations is None else migrations
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migration (
            version    INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            checksum   TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
        ) STRICT
        """
    )
    connection.commit()
    applied = {
        row[0]: row[1]
        for row in connection.execute("SELECT version, checksum FROM schema_migration")
    }

    unknown = applied.keys() - {migration.version for migration in available}
    if unknown:
        raise MigrationError(f"la base es más nueva que el código: versiones {sorted(unknown)}")
    for migration in available:
        if migration.version in applied and applied[migration.version] != migration.checksum:
            raise MigrationError(
                f"{migration.name} cambió después de aplicarse; crea una migración nueva"
            )

    done = []
    for migration in available:
        if migration.version in applied:
            continue
        # name y checksum no pueden contener comillas: salen de _FILENAME y de hexdigest().
        record = (
            "INSERT INTO schema_migration (version, name, checksum) "  # noqa: S608
            f"VALUES ({migration.version}, '{migration.name}', '{migration.checksum}');"
        )
        try:
            connection.executescript(f"BEGIN;\n{migration.sql}\n{record}\nCOMMIT;")
        except sqlite3.Error:
            connection.rollback()
            raise
        done.append(migration.name)
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="ruta del archivo SQLite")
    args = parser.parse_args(argv)

    args.database.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(args.database)) as connection:
        done = migrate(connection)
    print(f"{args.database}: " + (", ".join(done) if done else "ya estaba al día"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
