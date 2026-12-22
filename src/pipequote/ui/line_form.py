"""Formulario para escribir una línea a mano. Lo comparten Lectura y Revisión."""

import streamlit as st

from pipequote.contracts.enums import AttributeCode, Category, RequestStatus, RequirementKind, Uom
from pipequote.domain.display import UOM_LABELS
from pipequote.domain.review import CAN_CORRECT_DATA
from pipequote.services.capture import (
    ManualLine,
    ManualProduct,
    ManualService,
    add_line,
    capture_request,
)
from pipequote.services.views import RequestView, attribute_names, category_attributes
from pipequote.ui import session
from pipequote.ui.text import CATEGORIES, REQUIREMENTS, read_decimal

_SERVICES = [
    RequirementKind.COATING,
    RequirementKind.TRANSPORT,
    RequirementKind.TEST,
    RequirementKind.OTHER,
]


def capture_form(view: RequestView, resolves: int | None = None) -> None:
    """`resolves`: aviso de texto sin interpretar que esta línea atiende."""
    is_first = view.status in {RequestStatus.PARSED, RequestStatus.MANUAL_ENTRY}
    scope = f"{view.request_id}-{resolves or 'new'}"
    kind = "Producto"
    if not is_first:
        kind = st.radio("Clase", ["Producto", "Servicio"], key=f"kind-{scope}", horizontal=True)
    category = None
    if kind == "Producto":
        category = st.selectbox(
            "Familia",
            list(Category),
            format_func=lambda item: CATEGORIES[item],
            key=f"category-{scope}",
        )
    with st.form(session.key("capture", scope, category), border=False):
        line = _product(category) if category else _service()
        reason = st.text_input("Motivo")
        if not session.submit("Añadir línea", CAN_CORRECT_DATA) or line is None:
            return
        terms = session.terms()
        if is_first:
            session.act(
                lambda db, actor: capture_request(
                    db, view.request_id, [line], terms, actor, reason
                ),
                "Línea añadida. Las demás se añaden en Revisión",
            )
        else:
            session.act(
                lambda db, actor: add_line(
                    db, view.request_id, line, terms, actor, reason, resolves=resolves
                ),
                "Línea añadida",
            )


def _service() -> ManualLine:
    kind = st.selectbox("Servicio", _SERVICES, format_func=lambda item: REQUIREMENTS[item])
    return ManualService(st.text_input("Descripción"), kind)


def _product(category: Category) -> ManualLine | None:
    """Lo que se deje vacío queda como dato pendiente. `None`: la cantidad no se entiende."""
    with session.database() as db:
        names = attribute_names(db)
        codes = category_attributes(db, category)
    description = st.text_input("Descripción", help="Tal como la escribió el cliente")
    amount, unit = st.columns(2)
    text = amount.text_input("Cantidad", help="Con punto decimal y sin separador de miles")
    uom = unit.selectbox(
        "Unidad",
        [None, *Uom],
        format_func=lambda item: UOM_LABELS[item] if item else "Pendiente",
    )
    values: dict[AttributeCode, str] = {}
    columns = st.columns(3)
    for position, code in enumerate(codes):
        value = columns[position % 3].text_input(names[code])
        if value.strip():
            values[code] = value.strip()
    st.caption("Deja vacío lo que no esté escrito: quedará como dato pendiente.")
    quantity = read_decimal(text, 3) if text.strip() else None
    if text.strip() and quantity is None:
        session.show_problem("escribe la cantidad con punto decimal, por ejemplo 12.5")
        return None
    return ManualProduct(description, category, quantity, uom, values)
