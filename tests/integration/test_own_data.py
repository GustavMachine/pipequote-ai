"""Trabajar con correos, catálogo y clientes propios, sin IA ni datos ficticios.

Los productos, precios y nombres de estas pruebas están inventados para ellas.
"""

import sqlite3
from collections.abc import Iterator, Sequence
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path

import pytest
import xlsxwriter
from openpyxl import load_workbook
from pypdf import PdfReader

from pipequote.contracts.enums import (
    AttributeCode,
    ExceptionCode,
    QuoteStatus,
    RequestStatus,
    Role,
)
from pipequote.services.capture import settle_extraction_issue
from pipequote.services.catalog import (
    catalog_summary,
    catalog_template,
    load_catalog,
    read_catalog,
)
from pipequote.services.common import Actor, ServiceError
from pipequote.services.intake import (
    assign_customer,
    receive_email,
    register_customer,
)
from pipequote.services.issuer import load_issuer, save_issuer
from pipequote.services.quotes import approve_quote, prepare_quote, render_quote
from pipequote.services.views import RequestView, list_customers, list_people, load_request_view
from pipequote.services.workspace import ReadingMode, Workspace, load_workspace

COMPANY = {
    "name": "Piping de Prueba & Cía.",
    "tax_id": "20000000001",
    "address": "Av. Inventada 123",
    "contact": "=1+1",
}
"""Inventada. El contacto comprueba que Excel no lo ejecuta como fórmula."""
HEADER = ["Código", "Descripción", "Unidad", "Precio", "Moneda", "Válido hasta", "Stock", "Marca"]
GATE = [
    "V-100",
    'Válvula compuerta 4" CL150 RF A216 WCB trim 8 API 600',
    "und",
    310.5,
    "USD",
    None,
    40,
    "Marca Uno",
]
PIPE = ["T-200", 'Tubo 4" SCH 40 A106 Gr.B sin costura B36.10M', "m", 28.75, "USD", None, 300, None]
ELBOW = ["C-300", 'Codo 90° radio largo 4" SCH 40 A234 WPB B16.9', "und", 19, "USD", None, 5, None]

BODY = """Buenas tardes, favor cotizar lo siguiente:
10 válvulas compuerta 4" CL150 RF A216 WCB trim 8 API 600
- 60 m de tubo 4" SCH 40 A106 Gr.B sin costura B36.10M
Además necesitamos unos 8 codos de 4 pulgadas para la misma línea.
También 20 bridas o las que tengan, de 4 pulgadas.
Saludos,
Persona de Prueba
"""


def book(rows: Sequence[Sequence[object]], header: Sequence[str] = HEADER) -> bytes:
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True}) as file:
        sheet = file.add_worksheet()
        for number, row in enumerate([header, *rows]):
            sheet.write_row(number, 0, row)
    return output.getvalue()


def email(body: str = BODY) -> bytes:
    message = EmailMessage()
    message["From"] = "compras@cliente.example"
    message["Subject"] = "Pedido de prueba"
    message["Message-ID"] = f"<{abs(hash(body))}@cliente.example>"
    message.set_content(body)
    return message.as_bytes()


@pytest.fixture
def own(tmp_path: Path) -> Workspace:
    config = tmp_path / "propio.toml"
    config.write_text(
        f'mode = "RULES"\nown_data = true\n[storage]\ndatabase = "{(tmp_path / "a.db").as_posix()}"'
        f'\noriginals = "{(tmp_path / "o").as_posix()}"\n'
        '[quote]\ncurrency = "USD"\nvalidity_days = 10\n',
        encoding="utf-8",
    )
    workspace = load_workspace(config)
    workspace.prepare()
    return workspace


@pytest.fixture
def db(own: Workspace) -> Iterator[sqlite3.Connection]:
    with own.open() as connection:
        yield connection


def actor(db: sqlite3.Connection, own: Workspace, role: Role = Role.SALES) -> Actor:
    return Actor(next(p.user_id for p in list_people(db) if p.role is role), own.now())


def load(db: sqlite3.Connection, own: Workspace, rows: Sequence[Sequence[object]]) -> None:
    load_catalog(db, read_catalog(db, book(rows)), own.terms(), actor(db, own), "lista.xlsx")


def interpreted(db: sqlite3.Connection, own: Workspace, body: str = BODY) -> RequestView:
    receipt = receive_email(db, email(body), own.originals, actor(db, own), is_synthetic=False)
    own.interpret(db, receipt.request_id)
    return load_request_view(db, receipt.request_id, own.terms())


# De punta a punta -------------------------------------------------------------------------------


def test_from_own_email_and_catalog_to_approved_documents(
    db: sqlite3.Connection, own: Workspace
) -> None:
    load(db, own, [GATE, PIPE, ELBOW])
    view = interpreted(db, own)

    assert view.interpretation is not None
    assert view.interpretation.model is None
    assert [line.state.line.quantity_e3 for line in view.lines] == [10_000, 60_000]
    valve = view.lines[0].state.line
    assert valve.description_raw == '10 válvulas compuerta 4" CL150 RF A216 WCB trim 8 API 600'
    assert view.lines[1].state.line.description_raw.startswith("60 m de tubo")
    left_out = [i for i in view.blocking if i.code is ExceptionCode.UNREFERENCED_ROW]
    assert [str(issue.detail["value"]).partition(",")[0] for issue in left_out] == [
        "Además necesitamos unos 8 codos de 4 pulgadas para la misma línea.",
        "También 20 bridas o las que tengan",
    ]

    sales, terms, number = actor(db, own), own.terms(), view.request_id
    for issue in left_out:
        settle_extraction_issue(db, issue.exception_id, terms, sales, "Lo confirmará por teléfono")
    save_issuer(db, sales, **COMPANY)
    customer = register_customer(db, "Cliente de Prueba", "", sales, is_synthetic=False)
    assign_customer(db, number, customer, terms, sales)
    for line in load_request_view(db, number, terms).lines:
        assert [(f.code, f.detail) for f in line.findings if f.is_blocking] == []
    assert load_request_view(db, number, terms).status is RequestStatus.READY
    prepared = prepare_quote(db, number, terms, sales)
    approve_quote(db, prepared.quote_id, actor(db, own, Role.APPROVER))
    [stored] = load_request_view(db, number, terms).quotes
    assert stored.status is QuoteStatus.APPROVED
    name, xlsx, pdf = render_quote(db, stored.quote_id)
    assert name.startswith("COT-")
    page = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    cells = [row[0] for row in load_workbook(BytesIO(xlsx)).worksheets[0].values]
    for text in ("Piping de Prueba & Cía.", "RUC 20000000001", "Av. Inventada 123", "=1+1"):
        assert text in page
        assert text in cells

    # Cambiar los datos después no toca lo aprobado.
    save_issuer(db, sales, name="Otro nombre")
    assert render_quote(db, stored.quote_id) == (name, xlsx, pdf)
    assert stored.priced.quote_number.startswith("COT-")
    assert stored.priced.subtotal_minor == 3_105_00 + 1_725_00
    assert not stored.priced.is_synthetic


def test_prose_is_never_read_nor_lost(db: sqlite3.Connection, own: Workspace) -> None:
    """En una frase las reglas no distinguen los datos: la solicitud pasa a captura manual."""
    load(db, own, [GATE])
    view = interpreted(db, own, "Necesitamos para el lunes unas válvulas de 4 pulgadas.")
    assert view.status is RequestStatus.MANUAL_ENTRY
    assert not view.lines


# Base propia ------------------------------------------------------------------------------------


def test_own_database_starts_without_fictitious_data(
    db: sqlite3.Connection, own: Workspace
) -> None:
    own.prepare()
    assert catalog_summary(db).products == 0
    assert not list_customers(db)
    assert {person.role for person in list_people(db)} == set(Role)


def test_own_data_needs_the_real_date(tmp_path: Path) -> None:
    config = tmp_path / "propio.toml"
    config.write_text('mode = "RULES"\nown_data = true\ndemo_date = 2026-12-18\n')
    with pytest.raises(ValueError, match="demo_date"):
        load_workspace(config)


def test_project_configuration_for_own_data_stays_out_of_git(root: Path) -> None:
    workspace = load_workspace(root / "config/propio.toml")
    assert workspace.own_data
    assert workspace.mode is ReadingMode.RULES
    private = root / "data/local"
    assert private in workspace.database.parents
    assert private in workspace.originals.parents
    assert "data/local/" in (root / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_own_catalog_never_mixes_with_the_demo(
    catalog_db: sqlite3.Connection, own: Workspace
) -> None:
    reading = read_catalog(catalog_db, book([GATE]))
    with pytest.raises(ServiceError, match="demostración"):
        load_catalog(catalog_db, reading, own.terms(), actor(catalog_db, own), "lista.xlsx")


def test_customers_are_not_duplicated(db: sqlite3.Connection, own: Workspace) -> None:
    sales = actor(db, own)
    first = register_customer(db, "Cliente  Uno", "20 000000001", sales, is_synthetic=False)
    assert register_customer(db, "cliente uno", "", sales, is_synthetic=False) == first
    assert register_customer(db, "Otro nombre", "20000000001", sales, is_synthetic=False) == first
    assert list_customers(db) == {first: "Cliente Uno"}
    with pytest.raises(ServiceError, match="nombre"):
        register_customer(db, " ", "", sales, is_synthetic=False)


# Catálogo ---------------------------------------------------------------------------------------


def test_template_is_readable_once_filled(db: sqlite3.Connection) -> None:
    workbook = load_workbook(BytesIO(catalog_template(db)))
    with pytest.raises(StopIteration):
        next(workbook["Productos"].iter_rows(min_row=2))
    for column, value in enumerate(GATE, start=1):
        workbook["Productos"].cell(2, column, value)
    output = BytesIO()
    workbook.save(output)
    reading = read_catalog(db, output.getvalue())
    assert not reading.problems
    assert [product.row.sku for product in reading.products] == ["V-100"]


def test_technical_data_comes_from_the_description_without_guessing(db: sqlite3.Connection) -> None:
    reading = read_catalog(
        db,
        book(
            [
                GATE,
                ["R-1", 'Reducción concéntrica 4 x 2" SCH 40 A234 WPB', "und"],
                ["T-1", 'Tubo 4" A106 Gr.B', "m"],
            ]
        ),
    )
    valve, reducer, pipe = reading.products
    assert valve.attributes[AttributeCode.NPS] == "NPS:4"
    assert valve.missing == ()
    assert reducer.attributes[AttributeCode.NPS] == "NPS:4"
    assert reducer.attributes[AttributeCode.NPS_2] == "NPS:2"
    assert AttributeCode.SCHEDULE not in pipe.attributes
    assert AttributeCode.SCHEDULE in pipe.missing


def test_a_column_overrides_the_description(db: sqlite3.Connection) -> None:
    [schedule] = db.execute(
        "SELECT name_es FROM attribute_def WHERE attribute_code = 'schedule'"
    ).fetchone()
    header = ["Código", "Descripción", "Unidad", schedule]
    rows = [["T-1", 'Tubo 4" A106 Gr.B', "m", "SCH 80"], ["T-2", 'Tubo 4"', "m", "algo raro"]]
    reading = read_catalog(db, book(rows, header))
    assert reading.products[0].attributes[AttributeCode.SCHEDULE] == "SCH:80"
    assert "algo raro" in reading.problems[0].text


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({0: None}, "falta Código"),
        ({1: "Espárrago 5/8 A193 B7"}, "familia"),
        ({1: "Válvula compuerta CL150"}, "diámetro"),
        ({1: 'Válvula compuerta 36" CL150'}, "fuera del alcance"),
        ({2: "docena"}, "unidad"),
        ({3: "1,200.50"}, "precio"),
        ({3: 0}, "cero"),
        ({3: -5}, "negativo"),
        ({3: 1.23456}, "decimales"),
        ({4: None}, "moneda"),
        ({4: "EUR"}, "moneda"),
        ({5: "fin de mes"}, "fecha"),
        ({6: "bastante"}, "stock"),
    ],
)
def test_a_doubtful_row_is_explained_and_not_loaded(
    db: sqlite3.Connection, change: dict[int, object], reason: str
) -> None:
    row: list[object] = [change.get(i, value) for i, value in enumerate(GATE)]
    reading = read_catalog(db, book([row, PIPE]))
    [problem] = reading.problems
    assert reason in problem.text
    assert problem.row_no == 2
    assert [product.row.sku for product in reading.products] == ["T-200"]


def test_repeated_codes_and_unusable_files(db: sqlite3.Connection, own: Workspace) -> None:
    reading = read_catalog(db, book([GATE, GATE]))
    assert "fila 2" in reading.problems[0].text
    for content, reason in (
        (b"esto no es un Excel", "xlsx"),
        (book([["a", "b"]], ["Uno", "Dos"]), "títulos"),
        (book([["a", "b"]], ["Código", "Descripción"]), "Unidad"),
        (book([["a", "b", "c", "d"]], ["Código", "SKU", "Descripción", "Und"]), "dos columnas"),
    ):
        with pytest.raises(ServiceError, match=reason):
            read_catalog(db, content)
    with pytest.raises(ServiceError, match="ningún producto"):
        load(db, own, [])


def test_reloading_replaces_prices_and_withdraws_products(
    db: sqlite3.Connection, own: Workspace
) -> None:
    load(db, own, [GATE, PIPE])
    view = interpreted(db, own)
    before = {line.line_no: line.state.candidates for line in view.lines}
    assert before[1][0].price.unit_price_e4 == 3_105_000
    dearer = [*GATE[:3], 350, *GATE[4:]]
    load(db, own, [dearer])
    after = load_request_view(db, view.request_id, own.terms())
    # El precio nuevo se ve sin anular lo decidido; el producto retirado deja de proponerse.
    assert after.lines[0].state.candidates[0].candidate_id == before[1][0].candidate_id
    assert after.lines[0].state.candidates[0].price.unit_price_e4 == 3_500_000
    assert not after.lines[1].state.candidates
    assert catalog_summary(db).products == 1


def test_expired_and_missing_prices_block(db: sqlite3.Connection, own: Workspace) -> None:
    expired = [*GATE[:5], "01/02/2020", None, None]
    priceless = [*PIPE[:3], None, None, None, None, None]
    load(db, own, [expired, priceless])
    assert catalog_summary(db).without_price == 1
    codes = {issue.code for issue in interpreted(db, own).blocking}
    assert {ExceptionCode.PRICE_EXPIRED, ExceptionCode.NO_PRICE} <= codes


def test_only_commercial_roles_load_the_catalog(db: sqlite3.Connection, own: Workspace) -> None:
    reading = read_catalog(db, book([GATE]))
    with pytest.raises(ServiceError):
        load_catalog(db, reading, own.terms(), actor(db, own, Role.TECHNICAL), "lista.xlsx")
    assert catalog_summary(db).products == 0


# Empresa que cotiza -----------------------------------------------------------------------------


def test_issuer_changes_need_a_new_calculation(db: sqlite3.Connection, own: Workspace) -> None:
    load(db, own, [GATE, PIPE])
    body = '10 válvulas compuerta 4" CL150 RF A216 WCB trim 8 API 600'
    number, sales, terms = interpreted(db, own, body).request_id, actor(db, own), own.terms()
    customer = register_customer(db, "Cliente de Prueba", "", sales, is_synthetic=False)
    assign_customer(db, number, customer, terms, sales)
    approver = actor(db, own, Role.APPROVER)
    prepared = prepare_quote(db, number, terms, sales)
    assert prepared.priced.issuer is None
    save_issuer(db, sales, name="Piping de Prueba")
    with pytest.raises(ServiceError, match="volver a preparar"):
        approve_quote(db, prepared.quote_id, approver)
    again = prepare_quote(db, number, terms, sales)
    approved = approve_quote(db, again.quote_id, approver).quote
    assert approved.priced.issuer == load_issuer(db)
    with pytest.raises(sqlite3.IntegrityError, match="aprobada"):
        db.execute("UPDATE quote SET issuer_json = NULL")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"name": " "}, "nombre"),
        ({"tax_id": "2000000000"}, "RUC"),
        ({"tax_id": "20000000002"}, "RUC"),
        ({"address": "x" * 201}, "200"),
    ],
)
def test_issuer_rejects_typos(
    db: sqlite3.Connection, own: Workspace, change: dict[str, str], reason: str
) -> None:
    with pytest.raises(ServiceError, match=reason):
        save_issuer(db, actor(db, own), **(COMPANY | change))
    assert load_issuer(db) is None
