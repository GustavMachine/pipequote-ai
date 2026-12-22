"""Datos de la empresa que figuran en la cotización."""

import streamlit as st

from pipequote.domain.review import CAN_SET_AMOUNTS
from pipequote.services.issuer import MAX_LENGTH, load_issuer, save_issuer
from pipequote.ui import session


def render() -> None:
    st.title("Mi empresa")
    session.show_notice()
    with session.database() as db:
        issuer = load_issuer(db)
    st.markdown("Encabezan el PDF y el Excel de cada cotización. Se guardan solo en este equipo.")
    with st.form(session.key("issuer"), border=False):
        name = st.text_input(
            "Nombre o razón social", issuer.name if issuer else "", max_chars=MAX_LENGTH
        )
        tax_id = st.text_input("RUC (opcional)", (issuer and issuer.tax_id) or "", max_chars=20)
        address = st.text_input(
            "Dirección (opcional)", (issuer and issuer.address) or "", max_chars=MAX_LENGTH
        )
        contact = st.text_input(
            "Contacto (opcional)",
            (issuer and issuer.contact) or "",
            max_chars=MAX_LENGTH,
            help="Por ejemplo: teléfono, correo y página web",
        )
        st.caption("Las cotizaciones ya aprobadas conservan los datos con que se aprobaron.")
        if session.submit("Guardar", CAN_SET_AMOUNTS, primary=True):
            session.act(
                lambda db, actor: save_issuer(
                    db, actor, name=name, tax_id=tax_id, address=address, contact=contact
                ),
                "Datos guardados. Las cotizaciones pendientes hay que volver a calcularlas",
            )
