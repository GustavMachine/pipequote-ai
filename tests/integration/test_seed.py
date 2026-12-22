import shutil
import sqlite3
from pathlib import Path

import pytest

from pipequote.infrastructure.db.seed import SeedError, main, seed


@pytest.fixture
def data(tmp_path: Path, root: Path) -> Path:
    """Copia editable de los CSV versionados."""
    target = tmp_path / "data"
    for folder in ("reference", "synthetic"):
        shutil.copytree(root / "data" / folder, target / folder)
    return target


def append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8", newline="") as file:
        file.write(line + "\n")


def test_command_creates_a_usable_database_once(tmp_path: Path, root: Path) -> None:
    args = [str(tmp_path / "nueva" / "demo.db"), "--data", str(root / "data")]
    assert main(args) == 0
    assert main(args) == 1


def test_missing_folder_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "demo.db"), "--data", str(tmp_path / "nada")]) == 1
    assert "category.csv" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("file", "line", "message"),
    [
        ("synthetic/price.csv", "1,,USD,100,2026-12-15,2027-03-01,x", "vigencias superpuestas"),
        ("reference/tax_rate.csv", "1500,300,2029-06-01,,x", "vigencias superpuestas"),
        ("synthetic/price.csv", "9999,,USD,100,2026-12-15,,x", "línea 357: FOREIGN KEY"),
        ("synthetic/price.csv", "1,,USD,1.5,2028-01-01,,x", "cannot store REAL"),
        ("reference/term_alias.csv", "material,wcb,ASTM:OTRO", "UNIQUE"),
    ],
)
def test_incoherent_data_is_rejected_and_nothing_is_stored(
    db: sqlite3.Connection, data: Path, file: str, line: str, message: str
) -> None:
    append(data / file, line)
    with pytest.raises(SeedError, match=message):
        seed(db, data)
    assert db.execute("SELECT count(*) FROM category").fetchone()[0] == 0


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_catalog_value_outside_vocabulary_is_rejected(db: sqlite3.Connection, data: Path) -> None:
    replace(data / "synthetic/product.csv", "ASTM:A106-B", "ASTM:A999-Z")
    with pytest.raises(SeedError, match="ASTM:A999-Z"):
        seed(db, data)


def test_unknown_column_is_rejected(db: sqlite3.Connection, data: Path) -> None:
    replace(data / "reference/category.csv", "name_es", "nombre")
    with pytest.raises(SeedError, match="columnas desconocidas"):
        seed(db, data)
