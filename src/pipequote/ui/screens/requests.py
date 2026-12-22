"""P1. Bandeja de solicitudes."""

import sqlite3
from collections.abc import Callable
from functools import partial

import streamlit as st

from pipequote.contracts.enums import RequestStatus, Role
from pipequote.domain.review import CAN_CORRECT_DATA
from pipequote.services.common import Actor
from pipequote.services.intake import Receipt, receive_email, receive_files
from pipequote.services.views import RequestSummary, list_customers, list_requests
from pipequote.services.workspace import DemoCase, ReadingMode, demo_cases
from pipequote.ui import session
from pipequote.ui.text import QUOTE_STATUS, REQUEST_STATUS, ROLES, plain

_NEXT_STEP = {
    RequestStatus.RECEIVED: "Falta leer algún archivo",
    RequestStatus.PARSED: "Falta interpretarla",
    RequestStatus.MANUAL_ENTRY: "Falta escribir las líneas",
    RequestStatus.EXTRACTED: "Falta revisarla",
    RequestStatus.IN_REVIEW: "Falta revisarla",
    RequestStatus.READY: "Falta preparar la cotización",
    RequestStatus.QUOTED: "Sin pendientes",
    RequestStatus.FAILED: "No hay nada que cotizar",
}

_EMPTY_OWN = (
    "Todavía no hay solicitudes. Guarda el correo del cliente como .eml y súbelo aquí. "
    "Si aún no cargaste tus productos, empieza por Catálogo."
)


def render() -> None:
    st.title("Solicitudes")
    session.show_notice()
    own_data = session.workspace().own_data
    with session.database() as db:
        summaries = list_requests(db)
    if not summaries:
        st.info(
            _EMPTY_OWN if own_data else "Todavía no hay solicitudes. Carga un caso o un correo."
        )
    for summary in summaries:
        _row(summary)
    st.subheader("Cargar una solicitud")
    if not own_data:
        _demo()
    _upload(own_data)


def _row(summary: RequestSummary) -> None:
    with st.container(border=True):
        text, button = st.columns([5, 1], vertical_alignment="center")
        status = REQUEST_STATUS[summary.status]
        if summary.quote_status:
            status += f" · Cotización: {QUOTE_STATUS[summary.quote_status].lower()}"
        customer = plain(summary.customer_name or "Cliente sin identificar")
        kind = " · Datos sintéticos" if summary.is_synthetic else ""
        waiting = [
            f"{ROLES[role].lower()}, {count}" for role, count in summary.pending.items() if count
        ]
        text.markdown(f"**{summary.request_id}. {plain(summary.subject or 'Sin asunto')}**")
        text.caption(f"{customer} · {status}{kind}")
        text.caption(
            "Decisiones pendientes: " + "; ".join(waiting)
            if waiting
            else _NEXT_STEP[summary.status]
        )
        if button.button("Abrir", key=f"open-{summary.request_id}", width="stretch"):
            session.open_request(summary.request_id)
            session.go(_next_screen(summary))


def _next_screen(summary: RequestSummary) -> str:
    """La pantalla donde está el siguiente paso."""
    if summary.status is RequestStatus.QUOTED:
        return "cotizacion"
    if summary.status is RequestStatus.READY and not summary.pending[Role.SALES]:
        return "cotizacion"
    if summary.status in {RequestStatus.IN_REVIEW, RequestStatus.READY}:
        return "revision"
    return "lectura"


def _receive(operation: Callable[[sqlite3.Connection, Actor], Receipt]) -> None:
    def run(db: sqlite3.Connection, actor: Actor) -> Receipt:
        receipt = operation(db, actor)
        session.open_request(receipt.request_id)
        return receipt

    def outcome(receipt: Receipt) -> str:
        if receipt.is_duplicate:
            return f"Ya se había recibido: es la solicitud {receipt.request_id}. No se creó otra."
        return f"Solicitud {receipt.request_id} cargada."

    session.act(run, outcome, then="lectura")


def _demo() -> None:
    denied = session.only_for(CAN_CORRECT_DATA)
    case = st.selectbox(
        "Caso de demostración",
        demo_cases(),
        format_func=lambda case: plain(f"{case.code} · {case.title}"),
        key="demo-case",
    )
    st.caption(f"Qué debe pasar: {plain(case.expected)}")
    label = f"Cargar caso de demostración {case.code}"
    if st.button(label, disabled=denied is not None, help=denied):
        _receive(partial(_receive_demo, case))


def _receive_demo(case: DemoCase, db: sqlite3.Connection, actor: Actor) -> Receipt:
    originals = session.workspace().originals
    return receive_email(db, case.read(), originals, actor, is_synthetic=True)


def _upload(own_data: bool) -> None:
    with session.database() as db:
        customers = list_customers(db)
    expander = st.expander("Subir un correo o archivos", expanded=own_data)
    with expander, st.form(session.key("upload"), border=False):
        files = st.file_uploader(
            "Un correo .eml, o uno o varios archivos PDF, XLSX, CSV o TXT",
            type=["eml", "pdf", "xlsx", "csv", "txt"],
            accept_multiple_files=True,
        )
        subject = st.text_input("Asunto", help="Si subes un .eml se usa el del correo.")
        customer = st.selectbox(
            "Cliente",
            [None, *customers],
            format_func=lambda number: customers[number] if number else "Sin identificar todavía",
        )
        is_synthetic = not own_data and st.checkbox("Es un caso ficticio")
        if session.workspace().mode is ReadingMode.LIVE:
            st.warning("Al interpretar la solicitud, su texto se enviará a OpenAI.")
        if not session.submit("Cargar", CAN_CORRECT_DATA):
            return
        originals = session.workspace().originals
        uploads = [(file.name, file.getvalue()) for file in files]
        emails = [content for name, content in uploads if name.lower().endswith(".eml")]
        if emails and len(uploads) > 1:
            session.show_problem("sube el correo solo: sus adjuntos ya vienen dentro")
        elif emails:
            _receive(
                lambda db, actor: receive_email(
                    db,
                    emails[0],
                    originals,
                    actor,
                    is_synthetic=is_synthetic,
                    customer_id=customer,
                )
            )
        else:
            _receive(
                lambda db, actor: receive_files(
                    db,
                    uploads,
                    originals,
                    actor,
                    is_synthetic=is_synthetic,
                    subject=subject.strip() or None,
                    customer_id=customer,
                )
            )
