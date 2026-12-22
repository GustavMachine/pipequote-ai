"""Catálogo propio: plantilla, vista previa de lo que se entendió y carga."""

import streamlit as st

from pipequote.contracts.enums import AttributeCode
from pipequote.domain.display import UOM_LABELS, show_value
from pipequote.domain.review import CAN_SET_AMOUNTS
from pipequote.services.catalog import (
    CatalogProduct,
    CatalogReading,
    catalog_summary,
    catalog_template,
    load_catalog,
    read_catalog,
)
from pipequote.services.common import ServiceError
from pipequote.services.views import attribute_names
from pipequote.ui import session
from pipequote.ui.text import CATEGORIES, show_price

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def render() -> None:
    st.title("Catálogo")
    session.show_notice()
    with session.database() as db:
        summary = catalog_summary(db)
        template = catalog_template(db)
        names = attribute_names(db)
    if summary.products:
        st.markdown(
            f"Productos cargados: **{summary.products}**. Sin precio: {summary.without_price}."
        )
    else:
        st.info("Todavía no hay productos. Llena la plantilla en Excel y súbela aquí.")
    st.download_button("Descargar la plantilla", template, "catalogo.xlsx", _XLSX)
    file = st.file_uploader(
        "Tu catálogo en Excel",
        type=["xlsx"],
        key=session.key("catalog"),
        help="Sustituye al anterior: lo que no esté en el archivo deja de ofrecerse.",
    )
    if file is None:
        return
    try:
        with session.database() as db:
            reading = read_catalog(db, file.getvalue())
    except ServiceError as error:
        session.show_problem(str(error))
        return
    _preview(reading, names)
    denied = session.only_for(CAN_SET_AMOUNTS)
    if st.button(
        f"Cargar catálogo ({len(reading.products)})",
        type="primary",
        disabled=denied is not None or not reading.products,
        help=denied,
    ):
        terms = session.terms()
        session.act(
            lambda db, actor: load_catalog(db, reading, terms, actor, file.name),
            f"Catálogo cargado: {len(reading.products)}",
        )


def _preview(reading: CatalogReading, names: dict[AttributeCode, str]) -> None:
    st.subheader("Lo que se entendió")
    st.caption("Todavía no se ha guardado nada. Revisa que cada dato sea el correcto.")
    if reading.problems:
        st.warning(f"Filas que no se cargarán: {len(reading.problems)}. Corrígelas en el Excel.")
        st.dataframe(
            [{"Fila": problem.row_no, "Por qué": problem.text} for problem in reading.problems],
            hide_index=True,
        )
    incomplete = sum(bool(product.missing) for product in reading.products)
    if incomplete:
        st.info(
            f"Productos con algún dato técnico sin indicar: {incomplete}. Se cargan igual, pero "
            "un técnico tendrá que confirmarlos en cada cotización."
        )
    st.dataframe([_row(product, names) for product in reading.products], hide_index=True)


def _row(product: CatalogProduct, names: dict[AttributeCode, str]) -> dict[str, str]:
    row = product.row
    price = "Sin precio"
    if row.price_e4 is not None and row.currency is not None:
        price = show_price(row.price_e4, row.currency)
    return {
        "Código": row.sku,
        "Descripción": row.description,
        "Familia": CATEGORIES[product.category],
        "Falta": ", ".join(names[code].lower() for code in product.missing),
        "Precio": price,
        "Unidad": UOM_LABELS[row.uom],
        "Datos técnicos": "; ".join(
            f"{names[code]}: {show_value(value)}" for code, value in product.attributes.items()
        ),
    }
