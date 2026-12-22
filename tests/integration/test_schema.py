"""El esquema real coincide con el diccionario de docs/03 y con los vocabularios de Python."""

import re
import sqlite3
from enum import StrEnum
from pathlib import Path

import pytest

from pipequote.contracts import enums

Column = tuple[str, bool, bool, str | None]  # tipo, admite nulo, es clave primaria, tabla foránea

ENUM_COLUMNS: dict[tuple[str, str], type[StrEnum]] = {
    ("app_user", "role"): enums.Role,
    ("request", "channel"): enums.Channel,
    ("request", "status"): enums.RequestStatus,
    ("document", "kind"): enums.DocumentKind,
    ("document", "parse_status"): enums.ParseStatus,
    ("llm_call", "mode"): enums.LlmMode,
    ("llm_call", "outcome"): enums.LlmOutcome,
    ("attribute_def", "data_type"): enums.AttributeDataType,
    ("category_attribute", "criticality"): enums.Criticality,
    ("product", "uom"): enums.Uom,
    ("service", "uom"): enums.Uom,
    ("price", "currency"): enums.Currency,
    ("norm_equivalence", "relation"): enums.EquivalenceRelation,
    ("norm_equivalence", "status"): enums.EquivalenceStatus,
    ("size_designation", "status"): enums.EquivalenceStatus,
    ("requirement", "nature"): enums.RequirementNature,
    ("requirement", "kind"): enums.RequirementKind,
    ("requirement", "billing"): enums.Billing,
    ("request_line", "line_type"): enums.LineType,
    ("request_line", "uom"): enums.Uom,
    ("line_attribute", "source_type"): enums.SourceType,
    ("line_attribute", "verification"): enums.Verification,
    ("match_candidate", "verdict"): enums.Verdict,
    ("match_check", "result"): enums.CheckResult,
    ("exception_case", "owner_role"): enums.Role,
    ("exception_case", "status"): enums.ExceptionStatus,
    ("line_decision", "decision_type"): enums.DecisionType,
    ("discount_policy", "role"): enums.Role,
    ("quote", "currency"): enums.Currency,
    ("quote", "status"): enums.QuoteStatus,
    ("quote_line", "status"): enums.QuoteLineStatus,
    ("quote_line", "uom"): enums.Uom,
    ("quote_line", "price_origin"): enums.PriceOrigin,
    ("audit_event", "actor_type"): enums.ActorType,
}


def documented_tables(root: Path) -> dict[str, dict[str, Column]]:
    text = (root / "docs/03-modelo-datos.md").read_text(encoding="utf-8")
    tables: dict[str, dict[str, Column]] = {}
    for name, body in re.findall(r"^### (\w+)\n\| Campo.*\n\|[-|]+\n((?:\|.*\n)+)", text, re.M):
        tables[name] = {}
        for row in body.strip().splitlines():
            field, kind, key, nullable, _ = (cell.strip() for cell in row.strip("|").split("|"))
            foreign = re.search(r"FK (\w+)", key)
            tables[name][field] = (
                kind,
                nullable == "Sí",
                "PK" in key,
                foreign[1] if foreign else None,
            )
    return tables


def actual_tables(db: sqlite3.Connection) -> dict[str, dict[str, Column]]:
    names = [
        row["name"]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if row["name"] != "schema_migration"
    ]
    tables: dict[str, dict[str, Column]] = {}
    for name in names:
        foreign = {
            row["from"]: row["table"] for row in db.execute(f"PRAGMA foreign_key_list({name})")
        }
        tables[name] = {
            row["name"]: (
                row["type"],
                not row["notnull"] and not row["pk"],
                bool(row["pk"]),
                foreign.get(row["name"]),
            )
            for row in db.execute(f"PRAGMA table_info({name})")
        }
    return tables


def test_schema_matches_data_dictionary(db: sqlite3.Connection, root: Path) -> None:
    documented = documented_tables(root)
    assert len(documented) > 20  # protege contra un cambio de formato que vacíe la lectura
    assert actual_tables(db) == documented


def enum_checks(db: sqlite3.Connection) -> dict[tuple[str, str], set[str]]:
    """Listas `CHECK (columna IN ('A', ...))` declaradas en la definición de cada columna."""
    checks = {}
    for row in db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'"):
        for column, values in re.findall(r"CHECK \(\s*(\w+) IN \(([^()]*'[^()]*)\)", row["sql"]):
            checks[row["name"], column] = set(re.findall(r"'(\w+)'", values))
    return checks


def test_sql_vocabularies_match_python(db: sqlite3.Connection) -> None:
    expected = {key: {str(member) for member in enum} for key, enum in ENUM_COLUMNS.items()}
    assert enum_checks(db) == expected


def test_exception_codes_match_documentation(root: Path) -> None:
    text = (root / "docs/07-excepciones-aprobacion.md").read_text(encoding="utf-8")
    catalog = text.split("## 2.")[1].split("## 3.")[0]
    documented = re.findall(r"^\| `([A-Z_]+)`", catalog, re.M)
    assert sorted(documented) == sorted(enums.ExceptionCode)


def test_all_tables_are_strict(db: sqlite3.Connection) -> None:
    tables = [
        row for row in db.execute("PRAGMA table_list") if not row["name"].startswith("sqlite")
    ]
    assert [row["name"] for row in tables if not row["strict"]] == []


def test_foreign_keys_are_enforced(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("INSERT INTO product_attribute VALUES (1, 'nps', 'NPS:4')")
