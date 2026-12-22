"""Estado de la sesión y acciones. Lo único que se guarda aquí es qué se está mirando."""

import sqlite3
from collections.abc import Callable, Sequence, Set
from contextlib import AbstractContextManager

import streamlit as st

from pipequote.contracts.enums import LineType, Role
from pipequote.services.common import Actor, QuoteTerms, ServiceError
from pipequote.services.evaluation import LineView
from pipequote.services.views import Person, RequestView, list_people, load_request_view
from pipequote.services.workspace import Workspace, load_workspace
from pipequote.ui.text import ROLES, line_title, plain


@st.cache_resource(show_spinner="Preparando la base de datos…")
def workspace() -> Workspace:
    """La configuración se lee al arrancar: para cambiarla hay que reiniciar la aplicación."""
    loaded = load_workspace()
    loaded.prepare()
    return loaded


def database() -> AbstractContextManager[sqlite3.Connection]:
    return workspace().open()


def terms() -> QuoteTerms:
    return workspace().terms()


def go(page: str) -> None:
    """Cambia de pantalla por su dirección, por ejemplo `revision`."""
    st.switch_page(st.session_state["pages"][page])


# Persona ----------------------------------------------------------------------------------------


def choose_person() -> None:
    with database() as db:
        people = list_people(db)
    # Al cambiar de página con un botón, Streamlit olvida el selector aunque lo siga mostrando. Sin
    # recuperarlo, la siguiente decisión se registraría a nombre de la primera persona.
    if "person" not in st.session_state and "actor" in st.session_state:
        st.session_state["person"] = st.session_state["actor"]
    st.session_state["actor"] = st.sidebar.selectbox(
        "Rol" if workspace().own_data else "Rol simulado",
        people,
        format_func=lambda person: ROLES[person.role],
        key="person",
        help="No hay contraseñas ni control de acceso real: cambia de rol para dar cada paso.",
    )


def person() -> Person:
    chosen: Person = st.session_state["actor"]
    return chosen


def allowed(roles: Set[Role]) -> bool:
    return person().role in roles


def only_for(roles: Set[Role]) -> str | None:
    """Ayuda de un botón desactivado, o `None` si la persona puede usarlo."""
    if allowed(roles):
        return None
    return "Corresponde a: " + " o ".join(ROLES[role].lower() for role in Role if role in roles)


def submit(label: str, roles: Set[Role], *, primary: bool = False) -> bool:
    """Botón de un formulario, desactivado con su explicación si no le toca a esta persona."""
    denied = only_for(roles)
    pressed = st.form_submit_button(
        label, disabled=denied is not None, type="primary" if primary else "secondary"
    )
    if denied:
        st.caption(denied)
    return pressed


# Acciones ---------------------------------------------------------------------------------------


def act[T](
    operation: Callable[[sqlite3.Connection, Actor], T],
    done: str | Callable[[T], str],
    *,
    then: str | None = None,
) -> None:
    """Ejecuta un caso de uso y vuelve a dibujar. Si no procede, explica por qué.

    `done` es lo que se informa al terminar y `then`, la pantalla a la que se pasa.
    """
    try:
        with database() as db:
            result = operation(db, Actor(person().user_id, workspace().now()))
    except ServiceError as error:
        show_problem(str(error))
        return
    except (sqlite3.OperationalError, OSError):
        # Base ocupada por otro programa, o disco lleno o protegido.
        show_problem(
            "no se guardó nada: la base de datos está ocupada o no se puede escribir en el disco. "
            "Vuelve a intentarlo."
        )
        return
    # Cambia las claves de los formularios: los que se usaron aparecen vacíos.
    st.session_state["round"] = st.session_state.get("round", 0) + 1
    st.session_state["notice"] = done if isinstance(done, str) else done(result)
    if then:
        go(then)
    st.rerun()


def show_problem(message: str) -> None:
    st.error(plain(message[:1].upper() + message[1:]), icon=":material/error:")


def show_notice() -> None:
    if notice := st.session_state.pop("notice", None):
        st.success(plain(notice), icon=":material/check:")


def key(*parts: object) -> str:
    return "-".join(map(str, (*parts, st.session_state.get("round", 0))))


# Solicitud y línea ------------------------------------------------------------------------------


def open_request(request_id: int) -> None:
    st.session_state["request_id"] = request_id
    st.session_state.pop("line_id", None)
    st.session_state.pop("datum", None)


def current_request(title: str) -> RequestView:
    """Cabecera común. Sin solicitud abierta, indica dónde elegirla y no sigue."""
    st.title(title)
    request_id = st.session_state.get("request_id")
    if request_id is None:
        st.info("Primero abre una solicitud.")
        if st.button("Ir a Solicitudes"):
            go("solicitudes")
        st.stop()
    with database() as db:
        view = load_request_view(db, request_id, terms())
    customer = plain(view.customer_name) if view.customer_name else "**cliente sin identificar**"
    st.markdown(f"Solicitud {request_id}: {plain(view.subject or 'sin asunto')} · {customer}")
    show_notice()
    return view


def select_line(line_id: int) -> None:
    st.session_state["line_id"] = line_id
    st.session_state.pop("datum", None)


_LONG_LIST = 12
"""Líneas a partir de las cuales la lista se desplaza aparte, para no perder de vista el detalle."""
_LIST_HEIGHT = 460


def choose_line(
    view: RequestView,
    screen: str,
    caption: Callable[[LineView], str] | None = None,
    *,
    products_only: bool = False,
) -> LineView | None:
    """Selector de línea. La elegida se conserva al cambiar de pantalla."""
    lines = {
        line.state.line.line_id: line
        for line in view.lines
        if not products_only or line.state.line.line_type is LineType.PRODUCT
    }
    if not lines:
        return None
    is_long = len(lines) > _LONG_LIST
    pending = {issue.line_id for issue in view.blocking} & lines.keys()
    if is_long and pending:
        label = f"Ver solo las que tienen bloqueos ({len(pending)} de {len(lines)})"
        if st.toggle(label, key=f"pending-{screen}"):
            lines = {number: line for number, line in lines.items() if number in pending}
    if st.session_state.get("line_id") not in lines:
        select_line(next(iter(lines)))
    widget = f"line-{screen}"
    st.session_state[widget] = st.session_state["line_id"]

    def title(line_id: int) -> str:
        return plain(line_title(lines[line_id].line_no, lines[line_id].state.line))

    captions: Sequence[str] | None = [caption(line) for line in lines.values()] if caption else None
    with st.container(height=_LIST_HEIGHT if is_long else "content", border=is_long):
        st.radio(
            "Línea",
            list(lines),
            format_func=title,
            captions=captions,
            key=widget,
            on_change=lambda: select_line(st.session_state[widget]),
        )
    return lines[st.session_state["line_id"]]
