"""Exportación para Power BI: totales, privacidad y coherencia con el modelo."""

import csv
import io
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest

from pipequote.analytics import report
from pipequote.analytics.export import export_tables
from pipequote.contracts.enums import (
    ExceptionCode,
    ExceptionStatus,
    LlmOutcome,
    QuoteStatus,
    RequestStatus,
    Verdict,
)

type Rows = list[dict[str, str]]

MODEL = report.TEMPLATE / "PipeQuote.SemanticModel/definition"
PAGES = report.TEMPLATE / "PipeQuote.Report/definition/pages"
QUERIES = Path(report.__file__).parent / "queries"
# Los CSV no llevan ninguna columna más: añadir una obliga a decidirlo aquí.
PUBLIC_TEXT = {
    "status",
    "category_code",
    "verdict",
    "outcome",
    "exception_code",
    "quote_number",
    "currency",
    "model",
}


@pytest.fixture(scope="module")
def simulated() -> Iterator[sqlite3.Connection]:
    with report.simulated() as connection:
        yield connection


@pytest.fixture
def db(simulated: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Copia de la actividad simulada, para poder cambiarla."""
    copy = sqlite3.connect(":memory:")
    copy.row_factory = sqlite3.Row
    simulated.backup(copy)
    yield copy
    copy.close()


def read(text: str) -> Rows:
    return list(csv.DictReader(io.StringIO(text)))


def export(connection: sqlite3.Connection) -> dict[str, Rows]:
    return {Path(name).stem: read(text) for name, text in export_tables(connection).items()}


def control(tables: dict[str, Rows]) -> dict[str, Decimal | None]:
    return {
        row["measure"]: Decimal(row["value"]) if row["value"] else None for row in tables["control"]
    }


def add_call(connection: sqlite3.Connection, request_id: int, mode: str, cost: int | None) -> None:
    connection.execute(
        "INSERT INTO llm_call (request_id, mode, model, prompt_version, schema_version,"
        " input_hash, cost_usd_e6, latency_ms, outcome, called_at, response_text)"
        " VALUES (?, ?, 'modelo', 'v1', '1.0', 'huella', ?, 900, 'EVIDENCE_ERROR',"
        " '2026-12-02T03:30:00Z', 'texto del cliente')",
        (request_id, mode, cost),
    )
    connection.commit()


def test_exported_rows_add_up_to_the_sql_totals(simulated: sqlite3.Connection) -> None:
    tables = export(simulated)
    expected = control(tables)
    approved = [row for row in tables["fact_quote"] if row["status"] == "Aprobada"]
    blocking = {
        row["exception_code"] for row in tables["dim_exception"] if row["is_blocking"] > "0"
    }
    blocks = [row for row in tables["fact_exception"] if row["exception_code"] in blocking]

    def total(column: str) -> Decimal:
        return sum((Decimal(row[column]) for row in approved), Decimal())

    assert len(tables["fact_request"]) == expected["Solicitudes recibidas"]
    assert len(tables["fact_line"]) == expected["Líneas pedidas"]
    assert len(blocks) == expected["Bloqueos"]
    assert Counter(row["status"] for row in blocks)["Abierta"] == expected["Bloqueos abiertos"]
    assert total("total") == expected["Importe aprobado"]
    assert total("taxable") + total("tax") == total("total")
    assert total("line_discount") + total("global_discount") == expected["Descuento aprobado"]
    assert total("gross") - total("line_discount") - total("global_discount") == total("taxable")
    outcomes = Counter(row["outcome"] for row in tables["fact_line"])
    assert outcomes["No cotizada"] == expected["Líneas no cotizadas"]


def test_every_row_finds_its_dimensions(simulated: sqlite3.Connection) -> None:
    tables = export(simulated)
    keys = {
        "customer_id": {row["customer_id"] for row in tables["dim_customer"]},
        "category_code": {row["category_code"] for row in tables["dim_category"]},
        "exception_code": {row["exception_code"] for row in tables["dim_exception"]},
    }
    days = [row["date"] for row in tables["dim_date"]]
    assert len(days) == len(set(days))
    for name in (name for name in tables if name.startswith("fact_")):
        for row in tables[name]:
            assert all(row[key] in values for key, values in keys.items() if key in row)
            assert all(value in days for key, value in row.items() if key.endswith("_date"))


def test_client_text_is_never_exported(db: sqlite3.Connection) -> None:
    add_call(db, 1, "LIVE", 10)
    tables = export_tables(db)
    for name, text in tables.items():
        if name.startswith("fact_"):
            for row in read(text):
                for column, value in row.items():
                    is_number = re.fullmatch(r"[\d.-]*", value)
                    assert is_number or column in PUBLIC_TEXT, (name, column, value)
    everything = "\n".join(tables.values())
    private = [
        value
        for query in (
            "SELECT subject FROM request",
            "SELECT sender FROM request",
            "SELECT description_raw FROM request_line",
            "SELECT tax_id FROM customer",
            "SELECT response_text FROM llm_call",
            "SELECT justification FROM line_decision",
        )
        for (value,) in db.execute(query)
        if value
    ]
    assert len(private) > 300
    assert not [value for value in private if value in everything]


def test_only_live_calls_count_for_the_ai_page(db: sqlite3.Connection) -> None:
    assert db.execute("SELECT count(*) FROM llm_call WHERE mode = 'RECORDED'").fetchone()[0] > 0
    assert export(db)["fact_llm_call"] == []
    assert control(export(db))["Costo de IA"] == 0

    add_call(db, 1, "LIVE", 1234)
    tables = export(db)
    [call] = tables["fact_llm_call"]
    assert call["cost_usd_e6"] == "1234"
    assert call["outcome"] == "Con datos rechazados"
    assert call["called_date"] == "2026-12-01"  # las 22:30 en Lima, no el día siguiente
    assert control(tables)["Costo de IA"] == Decimal("0.001234")
    live = {row["request_id"] for row in tables["fact_line"] if row["is_live"] == "1"}
    assert live == {"1"}


def test_amounts_in_different_currencies_are_not_added(db: sqlite3.Connection) -> None:
    [row] = db.execute("SELECT min(quote_id) FROM quote WHERE status = 'PENDING_APPROVAL'")
    db.execute("UPDATE quote SET currency = 'PEN' WHERE quote_id = ?", tuple(row))
    db.commit()
    totals = control(export(db))
    assert totals.get("Importe por aprobar") is None
    assert totals["Importe aprobado"]


def test_every_state_has_a_name() -> None:
    for query, states in {
        "fact_request": RequestStatus,
        "fact_line": Verdict,
        "fact_exception": ExceptionStatus,
        "fact_quote": QuoteStatus,
        "fact_llm_call": LlmOutcome,
    }.items():
        text = (QUERIES / f"{query}.sql").read_text(encoding="utf-8")
        assert [state for state in states if f"WHEN '{state}' THEN" not in text] == []


def test_an_empty_database_can_be_exported(db: sqlite3.Connection) -> None:
    empty = sqlite3.connect(":memory:")
    empty.row_factory = sqlite3.Row
    script = "\n".join(
        row["sql"] + ";"
        for row in db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    )
    empty.executescript(script)
    tables = export(empty)
    empty.close()
    assert tables["dim_date"] == []
    assert len(tables["dim_exception"]) == len(ExceptionCode)


def test_the_simulation_is_repeatable_and_leaves_work_pending(
    simulated: sqlite3.Connection,
) -> None:
    with report.simulated() as again:
        assert export_tables(again) == export_tables(simulated)
    tables = export(simulated)
    assert {row["status"] for row in tables["fact_request"]} > {"Cotizada"}
    minutes = [int(row["minutes_to_approval"] or 0) for row in tables["fact_request"]]
    assert min(minutes) >= 0
    assert all(row["is_synthetic"] == "1" for row in tables["fact_request"])


# Modelo e informe ------------------------------------------------------------------------------


def model_tables() -> dict[str, str]:
    return {path.stem: path.read_text(encoding="utf-8") for path in MODEL.glob("tables/*.tmdl")}


def test_the_model_reads_exactly_the_exported_columns(
    simulated: sqlite3.Connection, tmp_path: Path
) -> None:
    report.write_data(simulated, tmp_path)
    read_files = set()
    for text in model_tables().values():
        found = re.search(r'Carpeta & "([\w.]+)"', text)
        assert found is not None
        read_files.add(found[1])
        header = (tmp_path / found[1]).read_text(encoding="utf-8").splitlines()[0].split(",")
        assert re.findall(r"sourceColumn: (\w+)", text) == header
        assert re.findall(r'\{"(\w+)", ', text) == header
    assert read_files == {path.name for path in tmp_path.iterdir()}


def test_every_sql_total_is_compared_with_its_measure(simulated: sqlite3.Connection) -> None:
    compared = re.findall(r'"([^"]+)", \[([^\]]+)\]', model_tables()["Control"])
    assert all(name == measure for name, measure in compared)
    assert [name for name, _ in compared] == list(control(export(simulated)))


def test_every_field_of_the_report_exists_in_the_model() -> None:
    fields = {
        (table, name.strip("'"))
        for table, text in model_tables().items()
        for name in re.findall(r"^\t(?:measure|column) ('[^']+'|\w+)", text, re.MULTILINE)
    }
    used = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "Property" in node:
                used.add((node["Expression"]["SourceRef"]["Entity"], node["Property"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    pages = json.loads((PAGES / "pages.json").read_text(encoding="utf-8"))["pageOrder"]
    assert pages == ["operacion", "excepciones", "comercial", "ia", "comprobacion"]
    for page in pages:
        header = (PAGES / page / "visuals/encabezado/visual.json").read_text(encoding="utf-8")
        assert '"Property": "Rótulo"' in header
        for path in (PAGES / page).rglob("visual.json"):
            walk(json.loads(path.read_text(encoding="utf-8")))
    assert used
    assert used - fields == set()


def test_the_repository_has_no_personal_paths_nor_data() -> None:
    for path in report.TEMPLATE.rglob("*"):
        if path.is_file() and path.suffix not in {".png", ".jpg"}:
            text = path.read_text(encoding="utf-8")
            assert "Users" not in text, path
            assert path.suffix != ".csv"


def folder(output: Path) -> str:
    text = (output / "PipeQuote.SemanticModel/definition/expressions.tmdl").read_text("utf-8")
    found = re.search(r'Carpeta = "([^"]+)"', text)
    assert found is not None
    return found[1]


def test_the_working_copy_keeps_changes_until_reset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, simulated: sqlite3.Connection
) -> None:
    database, output = tmp_path / "app.db", tmp_path / "informe"
    target = sqlite3.connect(database)
    simulated.backup(target)
    target.execute("UPDATE request SET is_synthetic = 0 WHERE request_id = 1")
    target.commit()
    target.close()
    run = ["--database", str(database), "--output", str(output)]

    assert report.main(run) == 0
    assert folder(output) == f"{output / 'datos'}\\"
    assert "INCLUYE SOLICITUDES REALES" in (output / "datos/about.csv").read_text(encoding="utf-8")

    page = output / "PipeQuote.Report/definition/pages/pages.json"
    page.write_text("{}", encoding="utf-8")
    assert report.main(run) == 0
    assert page.read_text(encoding="utf-8") == "{}"
    assert report.main([*run, "--reset"]) == 0
    assert page.read_text(encoding="utf-8") != "{}"

    saved = tmp_path / "repositorio"
    local = output / "PipeQuote.SemanticModel/.pbi/cache.abf"
    local.parent.mkdir()
    local.write_text("datos", encoding="utf-8")
    monkeypatch.setattr(report, "TEMPLATE", saved)
    assert report.main(["--save", "--output", str(output)]) == 0
    assert folder(saved) == "C:\\PipeQuote\\"
    assert not list(saved.rglob(".pbi"))
    assert not list(saved.rglob("*.csv"))


def test_missing_files_are_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert report.main(["--database", str(tmp_path / "no.db"), "--output", str(tmp_path)]) == 1
    assert report.main(["--save", "--output", str(tmp_path)]) == 1
    assert "No existe" in capsys.readouterr().err
