"""Recorre la interfaz como lo haría una persona, sin navegador."""

from collections.abc import Iterator
from contextlib import closing
from io import BytesIO
from pathlib import Path

import pytest
import streamlit as st
import xlsxwriter
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from pipequote.contracts.enums import Role
from pipequote.infrastructure.db.connection import connect
from pipequote.services.workspace import CONFIG_VARIABLE
from pipequote.ui.screens import reading
from pipequote.ui.text import ACTIONS, ROLES

APP = Path(__file__).parents[2] / "src/pipequote/ui/app.py"


class Screen:
    """La aplicación abierta en una base nueva."""

    def __init__(self, directory: Path) -> None:
        self.database = directory / "app.db"
        self.app = AppTest.from_file(str(APP), default_timeout=30).run()
        self.check()

    def check(self) -> None:
        assert not self.app.exception, [item.value for item in self.app.exception]

    def be(self, role: Role) -> None:
        people = self.app.selectbox(key="person")
        people.select(next(p for p in people.options if p == ROLES[role])).run()
        self.check()

    def press(self, label: str) -> None:
        buttons = [b for b in self.app.button if b.label == label]
        assert buttons, f"no hay botón «{label}»: {[b.label for b in self.app.button]}"
        assert not buttons[0].disabled, f"«{label}» está desactivado"
        buttons[0].click().run()
        self.check()

    def go(self, page: str) -> None:
        """Como pulsar el menú. AppTest solo ofrece cambiar a páginas que sean archivos."""
        self.app._page_hash = calc_hash(page)
        self.app.run()
        self.check()

    def write(self, label: str, value: str, form: str) -> None:
        fields = [t for t in self.app.text_input if t.label == label and form in t.form_id]
        assert len(fields) == 1, (label, form, [t.form_id for t in self.app.text_input])
        fields[0].input(value)

    def submit(self, label: str, form: str) -> None:
        buttons = [b for b in self.app.button if b.label == label and form in (b.form_id or "")]
        assert len(buttons) == 1, (label, form)
        assert not buttons[0].disabled, f"«{label}» está desactivado"
        buttons[0].click().run()
        self.check()

    def line(self, number: int, screen: str) -> None:
        radio = self.app.radio(key=f"line-{screen}")
        radio.set_value(next(o for o in radio.options if o.startswith(f"{number}\\."))).run()
        self.check()

    def errors(self) -> list[str]:
        return [item.value for item in self.app.error]

    def text(self) -> str:
        kinds = (self.app.markdown, self.app.caption, self.app.html, self.app.info)
        parts = [str(i.value) for kind in kinds for i in kind]
        parts += [str(i.value) for i in (*self.app.warning, *self.app.success)]
        return "\n".join(parts)


@pytest.fixture
def screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Screen]:
    config = tmp_path / "app.toml"
    config.write_text(
        f"""
        mode = "RECORDED"
        demo_date = 2026-12-18
        [storage]
        database = "{(tmp_path / "app.db").as_posix()}"
        originals = "{(tmp_path / "originales").as_posix()}"
        [quote]
        currency = "USD"
        validity_days = 10
        """,
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VARIABLE, str(config))
    st.cache_resource.clear()
    yield Screen(tmp_path)
    st.cache_resource.clear()


SALES, TECHNICAL, APPROVER = Role.SALES, Role.TECHNICAL, Role.APPROVER


def load_s01(screen: Screen) -> None:
    screen.press("Cargar caso de demostración S01")
    screen.press("Interpretar la solicitud")


def test_s01_from_email_to_approved_quote(screen: Screen) -> None:
    """Criterio de salida de F5: se recorre completo sin consola ni acceso a la base."""
    load_s01(screen)
    assert "preparada para la demostración, no por un modelo" in screen.text()

    # El técnico acepta una alternativa para el tubo STD.
    screen.be(TECHNICAL)
    screen.go("comparacion")
    screen.line(3, "comparison")
    choose_candidate(screen, "DEMO-PIPE-4-S40-A106B")
    screen.write("Motivo", "Decisión simulada", "decide")
    screen.submit("Aceptar para esta línea", "decide")

    # El comercial pone precio a los servicios y propone no cotizar la válvula.
    screen.be(SALES)
    screen.go("revision")
    for number, price in ((4, "380.00"), (5, "250.00")):
        screen.line(number, "review")
        screen.go("lectura")
        screen.write("Cantidad", "1", "quantity")
        unit = next(s for s in screen.app.selectbox if s.label == "Unidad")
        unit.select("serv.")
        screen.write("Motivo", "Servicio global", "quantity")
        screen.submit("Guardar cantidad", "quantity")
        screen.go("revision")
        screen.write("Precio unitario en USD, sin IGV", price, "price")
        screen.write("Motivo", "Precio ficticio", "price")
        screen.submit("Fijar precio", "price")
    screen.line(3, "review")
    screen.write("Descuento, en %", "5", "discount")
    screen.write("Motivo", "Volumen", "discount")
    screen.submit("Fijar descuento", "discount")
    screen.write("Descuento sobre el subtotal, en %", "2", "global")
    screen.write("Motivo", "Descuento comercial", "global")
    screen.submit("Fijar descuento global", "global")
    screen.line(1, "review")
    screen.write("Motivo", "El cliente no indicó el trim", "propose")
    screen.submit("Proponer exclusión", "propose")

    screen.be(APPROVER)
    assert "El cliente no indicó el trim" in screen.text()
    screen.write("Motivo", "Pendiente: material del trim", "exclude")
    screen.submit("Excluir línea", "exclude")
    screen.press("Ir a Cotización")

    # Falta el cliente: se calcula, pero no se puede aprobar.
    screen.be(SALES)
    assert "Falta identificar al cliente" in screen.text()
    customer = next(s for s in screen.app.selectbox if s.label == "Cliente")
    customer.select("Minera Cerro Ficticio")
    screen.submit("Guardar cliente", "customer")
    screen.press("Preparar cotización")
    assert next(b for b in screen.app.button if b.label == "Aprobar versión 1").disabled

    screen.be(APPROVER)
    screen.submit("Aprobar versión 1", "approve")
    assert "2\u00a0894.17" in screen.text()
    labels = [button.label for button in screen.app.download_button]
    assert labels == ["Descargar cotización en PDF", "Descargar cotización en Excel"]

    with closing(connect(screen.database)) as db:
        rows = db.execute("SELECT status, total_minor FROM quote").fetchall()
        actions = {row[0] for row in db.execute("SELECT DISTINCT action FROM audit_event")}
    assert [tuple(row) for row in rows] == [("APPROVED", 289417)]
    assert actions <= set(ACTIONS)

    screen.go("historial")
    assert "Cotización aprobada" in screen.text()
    assert "lista_materiales.xlsx, Hoja Materiales, Fila 3" in screen.text()
    screen.go("solicitudes")
    assert "Cotización: aprobada" in screen.text()


def test_every_screen_opens_without_a_request(screen: Screen) -> None:
    for page in ("lectura", "revision", "comparacion", "cotizacion", "historial"):
        screen.go(page)
        assert "Primero abre una solicitud" in screen.text()
    screen.go("equivalencias")
    assert "No hay ninguna" in screen.text()


def test_rejected_action_changes_nothing_and_explains(screen: Screen) -> None:
    load_s01(screen)
    screen.go("revision")
    screen.line(4, "review")
    for price, reason, problem in (
        ("1,200", "x", "punto decimal"),
        ("0", "x", "punto decimal"),
        ("380.00", "  ", "Falta escribir el motivo"),
    ):
        screen.write("Precio unitario en USD, sin IGV", price, "price")
        screen.write("Motivo", reason, "price")
        screen.submit("Fijar precio", "price")
        assert any(problem in error for error in screen.errors()), (price, screen.errors())
    with closing(connect(screen.database)) as db:
        assert db.execute("SELECT count(*) FROM line_decision").fetchone()[0] == 0


def test_same_email_is_not_loaded_twice(screen: Screen) -> None:
    screen.press("Cargar caso de demostración S01")
    screen.go("solicitudes")
    screen.press("Cargar caso de demostración S01")
    assert "Ya se había recibido" in screen.text()


def choose_candidate(screen: Screen, sku: str) -> None:
    candidates = next(s for s in screen.app.selectbox if s.label.startswith("Candidato"))
    candidates.select(next(o for o in candidates.options if sku in o)).run()
    screen.check()


def test_tied_candidates_are_shown_without_suggesting_one(screen: Screen) -> None:
    load_s01(screen)
    screen.go("comparacion")
    screen.line(3, "comparison")
    assert "3 candidatos empatan" in screen.text()
    assert "Schedule o espesor: SCH 160" in screen.text()
    assert "Aceptar para esta línea" not in [b.label for b in screen.app.button]


def test_roles_only_enable_what_is_theirs(screen: Screen) -> None:
    load_s01(screen)
    screen.go("comparacion")
    screen.line(3, "comparison")
    choose_candidate(screen, "DEMO-PIPE-4-S40-A106B")
    accept = next(b for b in screen.app.button if b.label == "Aceptar para esta línea")
    assert accept.disabled
    assert "Corresponde a: técnico" in screen.text()


def test_equivalence_goes_from_proposal_to_approval(screen: Screen) -> None:
    load_s01(screen)
    screen.go("comparacion")
    screen.line(3, "comparison")
    choose_candidate(screen, "DEMO-PIPE-4-S40-A106B")
    screen.write("Norma, edición y cláusula que lo sustenta", "Fuente ficticia", "equivalence")
    screen.submit("Proponer", "equivalence")
    screen.be(TECHNICAL)
    screen.go("equivalencias")
    screen.write("Motivo", "Prueba", "equivalence-1")
    screen.submit("Aprobar", "equivalence-1")
    assert any("contrastó la norma" in error for error in screen.errors())
    next(c for c in screen.app.checkbox if c.label == "Contrasté la norma citada").check()
    screen.write("Motivo", "Prueba", "equivalence-1")
    screen.submit("Aprobar", "equivalence-1")
    assert "Líneas comparadas de nuevo: 1" in screen.text().replace("\\", "")
    screen.go("comparacion")
    assert "Equivalencia aprobada (n.º 1)" in screen.text()


def test_manual_capture_replaces_the_model(screen: Screen) -> None:
    screen.app.file_uploader[0].upload("pedido.txt", b"2 bridas WN 4 pulg CL150", "text/plain")
    screen.submit("Cargar", "upload")
    screen.press("Interpretar la solicitud")
    assert any("No hay una respuesta grabada" in error for error in screen.errors())
    category = next(s for s in screen.app.selectbox if s.label == "Familia")
    category.select("Brida").run()
    screen.write("Descripción", "Brida WN", "capture")
    screen.write("Cantidad", "2", "capture")
    screen.write("Diámetro nominal", '4"', "capture")
    screen.write("Motivo", "Sin respuesta grabada", "capture")
    screen.submit("Añadir línea", "capture")
    assert "Líneas escritas por una persona" in screen.text()


def test_reading_opens_the_page_where_the_line_is(
    screen: Screen, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reading, "_PAGE_SIZE", 2)
    load_s01(screen)
    assert "Fila 2" in "".join(b.label for b in screen.app.button)
    screen.line(3, "reading")
    places = "".join(b.label for b in screen.app.button)
    assert "Fila 4" in places
    assert "Fila 2" not in places


def test_a_busy_database_is_explained_and_the_action_can_be_repeated(screen: Screen) -> None:
    with closing(connect(screen.database)) as other:
        other.execute("BEGIN IMMEDIATE")
        screen.press("Cargar caso de demostración S01")
        assert any("no se guardó nada" in error.lower() for error in screen.errors())
        other.rollback()
    screen.press("Cargar caso de demostración S01")
    assert "Solicitud 1 cargada" in screen.text()


def test_every_demo_case_can_be_chosen_and_says_what_to_expect(screen: Screen) -> None:
    case = screen.app.selectbox(key="demo-case")
    assert len(case.options) == 13
    case.select(next(option for option in case.options if option.startswith("S09"))).run()
    screen.check()
    assert "No se convierte ni se estima ningún precio" in screen.text()
    screen.press("Cargar caso de demostración S09")
    screen.press("Interpretar la solicitud")
    screen.go("revision")
    assert "3 bloqueos" in screen.text()


def test_a_long_list_can_be_reduced_to_what_is_pending(screen: Screen) -> None:
    case = screen.app.selectbox(key="demo-case")
    case.select(next(option for option in case.options if option.startswith("S08"))).run()
    screen.press("Cargar caso de demostración S08")
    screen.press("Interpretar la solicitud")
    screen.go("revision")
    assert len(screen.app.radio(key="line-review").options) == 100
    toggle = screen.app.toggle(key="pending-review")
    assert toggle.label == "Ver solo las que tienen bloqueos (14 de 100)"
    toggle.set_value(True).run()
    screen.check()
    pending = screen.app.radio(key="line-review")
    assert len(pending.options) == 14
    assert "Línea 2" in "".join(item.value for item in screen.app.subheader)


def test_unreadable_page_can_be_opened_before_deciding(screen: Screen) -> None:
    case = screen.app.selectbox(key="demo-case")
    case.select(next(option for option in case.options if option.startswith("S06"))).run()
    screen.press("Cargar caso de demostración S06")
    assert "Pág. 2: no tiene texto que se pueda leer" in screen.text().replace("\\", "")
    labels = [item.proto.label for item in screen.app.get("download_button")]
    assert labels == ["Descargar el archivo del cliente"]
    for path in (screen.database.parent / "originales").rglob("*"):
        if path.is_file():
            path.unlink()
    screen.go("lectura")
    assert "el archivo original falta" in screen.text()


def test_the_chosen_person_survives_buttons_that_change_page(screen: Screen) -> None:
    """Si no, las decisiones se firmarían con otro nombre que el que muestra el selector."""
    load_s01(screen)
    screen.go("solicitudes")
    screen.be(APPROVER)
    screen.press("Abrir")
    assert f"Persona simulada: {screen.app.selectbox(key='person').value.name}" in screen.text()
    assert screen.app.selectbox(key="person").value.role is APPROVER


# Datos propios ----------------------------------------------------------------------------------


@pytest.fixture
def own_screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Screen]:
    config = tmp_path / "propio.toml"
    config.write_text(
        f"""
        mode = "RULES"
        own_data = true
        [storage]
        database = "{(tmp_path / "app.db").as_posix()}"
        originals = "{(tmp_path / "originales").as_posix()}"
        [quote]
        currency = "USD"
        validity_days = 10
        """,
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VARIABLE, str(config))
    st.cache_resource.clear()
    yield Screen(tmp_path)
    st.cache_resource.clear()


def test_own_catalog_and_request_without_fictitious_data(own_screen: Screen) -> None:
    screen = own_screen
    assert "Catálogo y precios propios" in screen.text()
    assert "fictici" not in screen.text()
    assert not [s for s in screen.app.selectbox if s.label == "Caso de demostración"]
    assert not screen.app.checkbox

    screen.go("catalogo")
    rows = (
        ["Código", "Descripción", "Unidad", "Precio", "Moneda"],
        (
            ["B-1", 'Brida WN 4" CL150 RF SCH 40 A105 B16.5', "und", 50, "USD"],
            ["X-1", "Espárrago 5/8", "und", 1, "USD"],
        ),
    )
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True}) as book:
        sheet = book.add_worksheet()
        for number, row in enumerate([rows[0], *rows[1]]):
            sheet.write_row(number, 0, row)
    screen.app.file_uploader[0].upload("lista.xlsx", output.getvalue(), "application/zip").run()
    screen.check()
    assert "Filas que no se cargarán: 1" in screen.text()
    screen.press("Cargar catálogo (1)")
    assert "Productos cargados: **1**" in screen.text()

    screen.go("solicitudes")
    pedido = b'4 bridas WN 4" CL150 RF SCH 40 A105 B16.5'
    screen.app.file_uploader[0].upload("pedido.txt", pedido, "text/plain")
    screen.submit("Cargar", "upload")
    screen.press("Interpretar la solicitud")
    assert "Leído con reglas, sin IA" in screen.text()

    screen.go("cotizacion")
    screen.submit("Guardar cliente", "customer")
    assert any("cliente" in error for error in screen.errors())
    screen.write("Cliente nuevo", "Cliente de Prueba", "customer")
    screen.submit("Guardar cliente", "customer")
    screen.press("Preparar cotización")
    assert "200.00" in screen.text()
    assert "sintéticos" not in screen.text()
    assert "sin los datos de tu empresa" in screen.text()

    screen.go("empresa")
    screen.write("Nombre o razón social", "Piping de Prueba", "issuer")
    screen.submit("Guardar", "issuer")
    assert screen.app.text_input[0].value == "Piping de Prueba"
    screen.go("cotizacion")
    screen.press("Volver a calcular")
    assert "sin los datos de tu empresa" not in screen.text()
