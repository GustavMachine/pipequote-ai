"""Los datos de referencia coinciden con las decisiones aprobadas en docs/."""

import json
import re
import sqlite3
from pathlib import Path

from pipequote.contracts.enums import AttributeCode

CRITICALITY = {"C": "CRITICAL", "K": "CONTROLLED", "I": "INFORMATIVE"}


def test_criticality_matrix_matches_documentation(
    catalog_db: sqlite3.Connection, root: Path
) -> None:
    text = (root / "docs/05-motor-compatibilidad.md").read_text(encoding="utf-8")
    table = text.split("## 4.")[1].split("Notas:")[0]
    header, *rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in table.splitlines()
        if line.startswith("|") and not line.startswith("|---")
    ]
    documented = {}
    for name, *cells in rows:
        code = re.match(r"`(\w+)`", name)
        assert code is not None
        for category, cell in zip(header[1:], cells, strict=True):
            if cell != "–":
                documented[category, code[1]] = (CRITICALITY[cell[0]], "solo" in cell)

    actual = {
        (row["category_code"], row["attribute_code"]): (
            row["criticality"],
            row["applies_when"] is not None,
        )
        for row in catalog_db.execute("SELECT * FROM category_attribute")
    }
    assert actual == documented


def test_attribute_codes_match_python(catalog_db: sqlite3.Connection) -> None:
    codes = [row[0] for row in catalog_db.execute("SELECT attribute_code FROM attribute_def")]
    assert sorted(codes) == sorted(AttributeCode)


def test_conditions_use_known_vocabulary(catalog_db: sqlite3.Connection) -> None:
    known = {
        tuple(row)
        for row in catalog_db.execute(
            "SELECT DISTINCT attribute_code, canonical_value FROM term_alias"
        )
    }
    conditions = catalog_db.execute(
        "SELECT applies_when FROM category_attribute WHERE applies_when IS NOT NULL"
    ).fetchall()
    assert conditions
    for (condition,) in conditions:
        for attribute, values in json.loads(condition).items():
            assert {(attribute, value) for value in values} <= known


def test_aliases_are_already_normalized(catalog_db: sqlite3.Connection) -> None:
    aliases = [row[0] for row in catalog_db.execute("SELECT alias FROM term_alias")]
    assert [alias for alias in aliases if alias != " ".join(alias.lower().split())] == []


def test_ambiguous_terms_are_not_aliases(catalog_db: sqlite3.Connection) -> None:
    """«Check» no dice el tipo de retención y «codo 90» no dice el radio: no se adivina."""
    ambiguous = ("check", "retención", "retencion", "90", "90°", "45", "tee", "inoxidable", "acero")
    marks = ", ".join("?" * len(ambiguous))
    found = catalog_db.execute(f"SELECT alias FROM term_alias WHERE alias IN ({marks})", ambiguous)
    assert found.fetchall() == []


def test_distinct_designation_systems_stay_apart(catalog_db: sqlite3.Connection) -> None:
    def canonical(attribute: str, alias: str) -> str:
        row = catalog_db.execute(
            "SELECT canonical_value FROM term_alias WHERE attribute_code = ? AND alias = ?",
            (attribute, alias),
        ).fetchone()
        return str(row[0])

    assert canonical("schedule", "std") != canonical("schedule", "sch 40")
    assert canonical("schedule", "sch 40s") != canonical("schedule", "sch 40")
    assert canonical("class", "pn 16") != canonical("class", "150#")
    assert canonical("material", "a216 wcb") != canonical("material", "a105")


def test_nothing_is_approved_without_a_reviewer(catalog_db: sqlite3.Connection) -> None:
    """Decisión D2: la demo arranca sin conocimiento normativo aprobado."""
    assert catalog_db.execute("SELECT count(*) FROM norm_equivalence").fetchone()[0] == 0
    statuses = catalog_db.execute("SELECT DISTINCT status FROM size_designation").fetchall()
    assert [row[0] for row in statuses] == ["PROPOSED"]


def test_tax_rates_match_documentation(catalog_db: sqlite3.Connection, root: Path) -> None:
    text = (root / "docs/07-excepciones-aprobacion.md").read_text(encoding="utf-8")
    documented = {
        year: (round(float(igv) * 100), round(float(ipm) * 100))
        for year, igv, ipm in re.findall(r"^\| (\d{4}) \| ([\d.]+) % \| ([\d.]+) %", text, re.M)
    }
    actual = {}
    for row in catalog_db.execute("SELECT * FROM tax_rate"):
        year = row["valid_from"][:4]
        assert (row["valid_from"], row["valid_to"]) == (f"{year}-01-01", f"{year}-12-31")
        assert row["igv_bp"] + row["ipm_bp"] == 1800
        actual[year] = (row["igv_bp"], row["ipm_bp"])
    assert len(actual) == 4
    assert actual == documented
