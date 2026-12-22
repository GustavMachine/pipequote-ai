"""P7. Equivalencias generales: se proponen con su fuente y las firma un técnico."""

import streamlit as st

from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    EquivalenceRelation,
    EquivalenceStatus,
)
from pipequote.domain.display import show_value
from pipequote.domain.review import CAN_APPROVE_EQUIVALENCE, CAN_CORRECT_DATA
from pipequote.services.equivalences import (
    approve_equivalence,
    propose_equivalence,
    retire_equivalence,
)
from pipequote.services.views import EquivalenceRow, attribute_names, load_equivalences
from pipequote.ui import session
from pipequote.ui.text import CATEGORIES, EQUIVALENCE_STATUS, RELATIONS, plain


def render() -> None:
    st.title("Equivalencias")
    st.markdown(
        "Solo las aprobadas influyen en la comparación, y aun así la sustitución de cada línea "
        "la acepta un técnico."
    )
    session.show_notice()
    with session.database() as db:
        rows = load_equivalences(db)
        names = attribute_names(db)
    if not rows:
        st.info("No hay ninguna. El proyecto no trae equivalencias: nadie las ha contrastado.")
    for row in rows:
        _row(row, names)
    _propose(names)


def _row(row: EquivalenceRow, names: dict[AttributeCode, str]) -> None:
    with st.container(border=True):
        pair = f"pedido {show_value(row.requested)}, ofrecido {show_value(row.offered)}"
        st.markdown(
            f"**{row.equivalence_id}. {names[row.attribute_code]}**: {plain(pair)} · "
            f"{RELATIONS[row.relation]} · **{EQUIVALENCE_STATUS[row.status]}**"
        )
        st.caption(f"Alcance: {plain(_scope(row))} · Fuente: {plain(row.source_reference)}")
        if row.reviewed_by:
            st.caption(f"Aprobada por {plain(row.reviewed_by)} el {(row.reviewed_at or '')[:10]}")
        if row.status is EquivalenceStatus.RETIRED and row.approved_quotes:
            quotes = plain(", ".join(row.approved_quotes))
            st.warning(f"Se retiró después de usarse en: {quotes}. Conviene revisarlas.")
        if row.status is not EquivalenceStatus.RETIRED:
            with st.expander("Aprobar o retirar"):
                _decide(row)


def _scope(row: EquivalenceRow) -> str:
    parts = []
    for name, values in row.conditions.items():
        shown = [CATEGORIES[Category(v)] if name == "category" else show_value(v) for v in values]
        parts.append(", ".join(shown))
    return "; ".join(parts) or "todas las familias y diámetros"


def _decide(row: EquivalenceRow) -> None:
    number, terms = row.equivalence_id, session.terms()
    is_proposed = row.status is EquivalenceStatus.PROPOSED
    with st.form(session.key("equivalence", number), border=False):
        checked = st.checkbox("Contrasté la norma citada") if is_proposed else False
        reason = st.text_input("Motivo")
        approve, retire = st.columns(2)
        approved = False
        if is_proposed:
            with approve:
                approved = session.submit("Aprobar", CAN_APPROVE_EQUIVALENCE, primary=True)
        with retire:
            retired = session.submit("Retirar", CAN_APPROVE_EQUIVALENCE)
    if approved and not checked:
        session.show_problem("para aprobar hay que confirmar que se contrastó la norma")
    elif approved:
        session.act(
            lambda db, actor: approve_equivalence(db, number, terms, actor, reason),
            lambda count: f"Aprobada. Líneas comparadas de nuevo: {count}",
        )
    elif retired:
        session.act(
            lambda db, actor: retire_equivalence(db, number, terms, actor, reason),
            lambda count: f"Retirada. Líneas comparadas de nuevo: {count}",
        )


def _propose(names: dict[AttributeCode, str]) -> None:
    st.subheader("Proponer una equivalencia")
    with st.form(session.key("new-equivalence")):
        code = st.selectbox("Atributo", [*AttributeCode], index=0, format_func=lambda c: names[c])
        left, middle, right = st.columns(3)
        requested = left.text_input("Valor pedido", help="Por ejemplo: STD")
        relation = middle.selectbox(
            "Relación", [*EquivalenceRelation], index=0, format_func=lambda item: RELATIONS[item]
        )
        offered = right.text_input("Valor ofrecido", help="Por ejemplo: SCH 40")
        categories = st.multiselect(
            "Familias", list(Category), format_func=lambda c: CATEGORIES[c], placeholder="Todas"
        )
        sizes = st.text_input("Diámetros, separados por comas", help="Vacío: todos")
        source = st.text_input("Norma, edición y cláusula que lo sustenta")
        st.caption("Va en un solo sentido: lo ofrecido en lugar de lo pedido, no al revés.")
        if session.submit("Proponer", CAN_CORRECT_DATA):
            session.act(
                lambda db, actor: propose_equivalence(
                    db,
                    code,
                    requested,
                    offered,
                    relation,
                    source,
                    actor,
                    categories=categories,
                    sizes=[size for size in sizes.split(",") if size.strip()],
                ),
                lambda number: f"Equivalencia n.º {number} propuesta",
            )
