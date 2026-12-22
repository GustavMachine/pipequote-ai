"""P5. Importes, aprobación y documentos."""

import sqlite3

import streamlit as st

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import PriceOrigin, QuoteLineStatus, QuoteStatus
from pipequote.contracts.quoting import PricedLine
from pipequote.domain.display import show_money, show_percent, show_scaled
from pipequote.domain.review import CAN_APPROVE, CAN_SET_AMOUNTS
from pipequote.services.common import Actor
from pipequote.services.intake import assign_customer, register_customer
from pipequote.services.quotes import approve_quote, prepare_quote, reject_quote, render_quote
from pipequote.services.views import RequestView, StoredQuote, list_customers
from pipequote.ui import session
from pipequote.ui.text import QUOTE_STATUS, plain, show_quantity, table

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def render() -> None:
    view = session.current_request("Cotización")
    if not view.lines:
        st.info("La solicitud todavía no se ha interpretado.")
        return
    _customer(view)
    _blockers(view)
    _prepare(view)
    if not view.quotes:
        st.info("Todavía no se ha preparado ninguna cotización.")
        return
    quotes = {quote.quote_id: quote for quote in view.quotes}
    chosen = next(iter(quotes))
    if len(quotes) > 1:
        chosen = st.selectbox("Versión", list(quotes), format_func=lambda n: _title(quotes[n]))
    _quote(view, quotes[chosen])


def _title(quote: StoredQuote) -> str:
    priced = quote.priced
    return f"{priced.quote_number} · versión {priced.quote_version} · {QUOTE_STATUS[quote.status]}"


def _customer(view: RequestView) -> None:
    with session.database() as db:
        customers = list_customers(db)
    title = "Cambiar el cliente" if view.customer_id else "Identificar al cliente"
    with (
        st.expander(title, expanded=view.customer_id is None),
        st.form(session.key("customer"), border=False),
    ):
        if view.sender:
            st.caption(f"Remitente del correo: {plain(view.sender)}. No prueba quién es.")
        numbers = list(customers)
        chosen = st.selectbox(
            "Cliente",
            numbers,
            index=numbers.index(view.customer_id) if view.customer_id else None,
            format_func=lambda number: customers[number],
            placeholder="Elige un cliente",
        )
        st.caption("Si no está en la lista, escríbelo:")
        name_column, tax_column = st.columns([3, 1])
        name = name_column.text_input("Cliente nuevo")
        tax_id = tax_column.text_input("RUC (opcional)")
        if session.submit("Guardar cliente", CAN_SET_AMOUNTS):
            _save_customer(view, chosen, name, tax_id)


def _save_customer(view: RequestView, chosen: int | None, name: str, tax_id: str) -> None:
    if chosen is None and not name.strip():
        session.show_problem("falta elegir o escribir el cliente")
        return
    terms = session.terms()

    def save(db: sqlite3.Connection, actor: Actor) -> None:
        customer = chosen
        if name.strip():
            customer = register_customer(db, name, tax_id, actor, is_synthetic=view.is_synthetic)
        if customer is not None:
            assign_customer(db, view.request_id, customer, terms, actor)

    session.act(save, "Cliente guardado")


def _blockers(view: RequestView) -> None:
    problems = [] if view.customer_id else ["Falta identificar al cliente"]
    numbers = {line.state.line.line_id: line.line_no for line in view.lines}
    for issue in view.blocking:
        where = f"Línea {numbers[issue.line_id]}: " if issue.line_id else ""
        problems.append(f"{where}{issue.policy.label}")
    if not problems:
        return
    items = "\n".join(f"- {plain(problem)}" for problem in problems)
    st.warning(f"**No se puede aprobar todavía**\n\n{items}")
    if view.blocking and st.button("Ir a Revisión"):
        session.go("revision")


def _prepare(view: RequestView) -> None:
    latest = view.quotes[0].status if view.quotes else None
    label = {
        None: "Preparar cotización",
        QuoteStatus.APPROVED: "Preparar una versión nueva",
    }.get(latest, "Volver a calcular")
    if latest is QuoteStatus.DRAFT:
        st.info("La solicitud cambió después del último cálculo. Vuelve a calcular para aprobarla.")
    denied = session.only_for(CAN_SET_AMOUNTS)
    waiting = latest is QuoteStatus.PENDING_APPROVAL
    if st.button(
        label,
        type="secondary" if waiting or latest is QuoteStatus.APPROVED else "primary",
        disabled=denied is not None,
        help=denied,
    ):
        terms = session.terms()
        session.act(
            lambda db, actor: prepare_quote(db, view.request_id, terms, actor),
            lambda quote: f"{_title(quote)}",
        )


# Una versión ------------------------------------------------------------------------------------


def _issuer_hint(quote: StoredQuote) -> None:
    """Sin emisor el documento es válido, pero casi nunca es lo que se quiere enviar."""
    is_open = quote.status in {QuoteStatus.DRAFT, QuoteStatus.PENDING_APPROVAL}
    if session.workspace().own_data and is_open and quote.priced.issuer is None:
        st.info(
            "El documento saldrá sin los datos de tu empresa. Escríbelos en Mi empresa y pulsa "
            "Volver a calcular."
        )


def _quote(view: RequestView, quote: StoredQuote) -> None:
    _issuer_hint(quote)
    priced = quote.priced
    st.subheader(_title(quote))
    stamp = " · Datos sintéticos" if priced.is_synthetic else ""
    st.caption(
        f"{plain(priced.customer_name or 'Cliente sin identificar')} · Emitida el "
        f"{priced.issue_date:%d/%m/%Y}, válida hasta el {priced.valid_until:%d/%m/%Y}{stamp}"
    )
    headers = ["N.º", "Descripción", "Cantidad", "P. unit.", "Dcto.", f"Neto {priced.currency}"]
    st.html(table(headers, [_row(line) for line in priced.lines], numeric=(3, 4, 5)))
    _, totals = st.columns([2, 1])
    totals.html(table(["Totales", str(priced.currency)], _totals(priced), numeric=(1,)))
    if quote.quote_id == view.quotes[0].quote_id and quote.status is QuoteStatus.PENDING_APPROVAL:
        _approve(quote)
    _download(quote)


def _row(line: PricedLine) -> tuple[str, ...]:
    description = f"{line.description} ({line.note})" if line.note else line.description
    quantity = show_quantity(line.quantity_e3, line.uom)
    if line.status is QuoteLineStatus.NOT_QUOTED or line.unit_price_e4 is None:
        return str(line.line_no), description, quantity, "No cotizada", "", ""
    if line.price_origin is PriceOrigin.MANUAL:
        description += " · Precio manual"
    return (
        str(line.line_no),
        description,
        quantity,
        show_scaled(line.unit_price_e4, 4, 2),
        show_percent(line.discount_bp) if line.discount_bp else "",
        show_money(line.net_minor or 0),
    )


def _totals(priced: PricedQuote) -> list[tuple[str, str]]:
    rows = [("Subtotal", show_money(priced.subtotal_minor))]
    if priced.global_discount_bp:
        label = f"Descuento global {show_percent(priced.global_discount_bp)}"
        rows.append((label, f"−{show_money(priced.global_discount_minor)}"))
    tax = priced.tax
    return [
        *rows,
        ("Base imponible", show_money(priced.taxable_minor)),
        (f"IGV {show_percent(tax.igv_bp + tax.ipm_bp)}", show_money(tax.tax_minor)),
        ("Total", show_money(priced.total_minor)),
    ]


def _approve(quote: StoredQuote) -> None:
    priced = quote.priced
    total = f"{priced.currency} {show_money(priced.total_minor)}"
    approve, reject = st.columns(2)
    with approve, st.form(session.key("approve", quote.quote_id)):
        st.markdown(f"Total: **{plain(total)}**")
        st.caption("Al aprobar, esta versión queda congelada.")
        if session.submit(f"Aprobar versión {priced.quote_version}", CAN_APPROVE, primary=True):
            session.act(
                lambda db, actor: approve_quote(db, quote.quote_id, actor),
                lambda done: " ".join(
                    ["Versión aprobada.", *(f"Aviso: {warning}." for warning in done.warnings)]
                ),
            )
    with reject, st.form(session.key("reject", quote.quote_id)):
        reason = st.text_input("Motivo del rechazo")
        if session.submit("Rechazar", CAN_APPROVE):
            session.act(
                lambda db, actor: reject_quote(db, quote.quote_id, actor, reason),
                "Cotización rechazada",
            )


def _download(quote: StoredQuote) -> None:
    """El sistema no envía nada: la persona descarga los archivos y los envía por su cuenta."""
    with session.database() as db:
        name, xlsx, pdf = render_quote(db, quote.quote_id)
    if quote.status is QuoteStatus.APPROVED:
        kind = "cotización"
        st.markdown("El sistema no envía la cotización. Descárgala y envíala tú.")
    else:
        kind = "borrador"
        st.caption("Estos archivos llevan una marca visible: no son una oferta vigente.")
    with st.container(horizontal=True):
        st.download_button(
            f"Descargar {kind} en PDF", pdf, f"{name}.pdf", "application/pdf", on_click="ignore"
        )
        st.download_button(
            f"Descargar {kind} en Excel", xlsx, f"{name}.xlsx", _XLSX, on_click="ignore"
        )
