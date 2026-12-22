import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import (
    Migration,
    MigrationError,
    load_migrations,
    main,
    migrate,
)

FIRST = Migration(1, "0001_first.sql", "CREATE TABLE a (x INTEGER) STRICT;")


def tables(db: sqlite3.Connection) -> set[str]:
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_creates_database_from_scratch_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "carpeta nueva" / "base.db"
    assert main([str(path)]) == 0
    assert "0001_initial.sql" in capsys.readouterr().out
    assert main([str(path)]) == 0
    assert "al día" in capsys.readouterr().out
    with closing(connect(path)) as db:
        assert "quote" in tables(db)


def test_failed_migration_leaves_no_trace() -> None:
    broken = Migration(
        2, "0002_broken.sql", "CREATE TABLE b (x INTEGER); INSERT INTO nada VALUES (1);"
    )
    with closing(connect(":memory:")) as db:
        with pytest.raises(sqlite3.OperationalError, match="nada"):
            migrate(db, [FIRST, broken])
        assert tables(db) == {"a", "schema_migration"}
        assert [row[0] for row in db.execute("SELECT version FROM schema_migration")] == [1]


def test_edited_migration_is_rejected() -> None:
    with closing(connect(":memory:")) as db:
        migrate(db, [FIRST])
        with pytest.raises(MigrationError, match="cambió después de aplicarse"):
            migrate(db, [Migration(1, FIRST.name, FIRST.sql + " ")])


def test_newer_database_is_rejected() -> None:
    with closing(connect(":memory:")) as db:
        migrate(db, [FIRST])
        with pytest.raises(MigrationError, match="más nueva"):
            migrate(db, [])


@pytest.mark.parametrize("names", [["0002_gap.sql"], ["1_corto.sql"], ["0001_a.sql", "0001_b.sql"]])
def test_bad_numbering_is_rejected(tmp_path: Path, names: list[str]) -> None:
    for name in names:
        (tmp_path / name).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)


def test_checksum_ignores_line_endings(tmp_path: Path) -> None:
    for folder, ending in (("lf", b"\n"), ("crlf", b"\r\n")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "0001_a.sql").write_bytes(b"SELECT 1;" + ending)
    assert load_migrations(tmp_path / "lf") == load_migrations(tmp_path / "crlf")
