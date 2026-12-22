"""Interfaz de PipeQuote AI.

Uso: streamlit run src/pipequote/ui/app.py
"""

import html

import streamlit as st

from pipequote.services.workspace import ReadingMode
from pipequote.ui import session
from pipequote.ui.screens import (
    catalog,
    comparison,
    equivalences,
    history,
    issuer,
    quote,
    reading,
    requests,
    review,
)

_STYLE = """
<style>
.pq-strip {display:flex; flex-wrap:wrap; gap:.25rem 1.5rem; padding:.45rem .8rem;
  border-left:4px solid #b25e09; background:#fdf4e7; color:#5c3206; font-size:.9rem}
.pq-scroll {overflow-x:auto}
table.pq {border-collapse:collapse; width:100%; font-size:.92rem}
table.pq th {text-align:left; font-weight:600; color:#42545d; border-bottom:2px solid #8fa1a9}
table.pq th, table.pq td {padding:.4rem .6rem; vertical-align:top}
table.pq td {border-bottom:1px solid #dde4e7}
table.pq .pq-n {text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap}
.pq-block {font-size:.92rem; overflow-wrap:anywhere; white-space:pre-line}
[class*="st-key-block-"] button {text-align:left; white-space:normal}
[class*="st-key-block-"] button * {white-space:normal; overflow:visible}
mark.pq-1 {background:#dcebf1; color:inherit; padding:0 .1em}
mark.pq-2 {background:#ffd479; color:inherit; padding:0 .1em; outline:2px solid #b25e09}
</style>
"""


_MODES = {
    ReadingMode.RECORDED: "<b>GRABADO</b>: sin red ni costo",
    ReadingMode.LIVE: "<b>EN VIVO</b>: envía texto a OpenAI",
    ReadingMode.RULES: "<b>SIN IA</b>: lee tablas y listas en este equipo",
}


def _strip() -> None:
    """Franja permanente: nadie debe confundir la demostración con datos reales."""
    workspace = session.workspace()
    parts = [
        _MODES[workspace.mode],
        "Catálogo y precios propios" if workspace.own_data else "Catálogo y precios sintéticos",
    ]
    if workspace.demo_date:
        parts.append(f"Fecha simulada: {workspace.demo_date:%d/%m/%Y}")
    label = "Rol" if workspace.own_data else "Persona simulada"
    parts.append(f"{label}: {html.escape(session.person().name)}")
    spans = "".join(f"<span>{part}</span>" for part in parts)
    st.html(f'{_STYLE}<div class="pq-strip">{spans}</div>')


st.set_page_config(page_title="PipeQuote AI", page_icon=":material/request_quote:", layout="wide")
pages = {
    "solicitudes": st.Page(
        requests.render, title="Solicitudes", url_path="solicitudes", default=True
    ),
    "lectura": st.Page(reading.render, title="Lectura", url_path="lectura"),
    "revision": st.Page(review.render, title="Revisión", url_path="revision"),
    "comparacion": st.Page(comparison.render, title="Comparación técnica", url_path="comparacion"),
    "cotizacion": st.Page(quote.render, title="Cotización", url_path="cotizacion"),
    "historial": st.Page(history.render, title="Historial", url_path="historial"),
    "equivalencias": st.Page(equivalences.render, title="Equivalencias", url_path="equivalencias"),
}
*work, knowledge = pages.values()
sections = {"Solicitud": work, "Conocimiento técnico": [knowledge]}
if session.workspace().own_data:
    pages["catalogo"] = st.Page(catalog.render, title="Catálogo", url_path="catalogo")
    pages["empresa"] = st.Page(issuer.render, title="Mi empresa", url_path="empresa")
    sections = {"Solicitud": work, "Datos": [pages["catalogo"], pages["empresa"], knowledge]}
st.session_state["pages"] = pages
page = st.navigation(sections)
session.choose_person()
_strip()
page.run()
