"""P6. Qué se decidió, quién y en qué se apoya cada importe."""

from collections.abc import Mapping

import streamlit as st
from pydantic import JsonValue

from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    QuoteStatus,
    Uom,
    Verdict,
)
from pipequote.domain.display import show_money, show_percent, show_value
from pipequote.services.common import LIMA
from pipequote.services.views import (
    HistoryEvent,
    LineTrace,
    RequestView,
    TraceStep,
    attribute_names,
    load_history,
    load_trace,
)
from pipequote.ui import session
from pipequote.ui.text import (
    ACTIONS,
    BILLINGS,
    CATEGORIES,
    QUOTE_STATUS,
    ROLES,
    VERDICTS,
    field_name,
    show_position,
    show_price,
    show_quantity,
    table,
)


def render() -> None:
    view = session.current_request("Historial")
    with session.database() as db:
        events = load_history(db, view.request_id)
        names = attribute_names(db)
    numbers = sorted({event.line_no for event in events if event.line_no})
    chosen = st.selectbox(
        "Mostrar",
        [None, *numbers],
        format_func=lambda number: f"Línea {number}" if number else "Toda la solicitud",
    )
    shown = [event for event in events if chosen is None or event.line_no == chosen]
    rows = [
        (
            f"{event.at.astimezone(LIMA):%d/%m/%Y %H:%M}",
            f"{event.person} ({ROLES[event.role].lower()})"
            if event.person and event.role
            else "Programa",
            str(event.line_no or "–"),
            ACTIONS.get(event.action, event.action) + (" (sin efecto)" if event.is_voided else ""),
            _summary(event, names),
        )
        for event in shown
    ]
    st.html(table(["Fecha", "Quién", "Línea", "Qué pasó", "Detalle"], rows))
    _trace(view, chosen)


def _summary(event: HistoryEvent, names: Mapping[AttributeCode, str]) -> str:
    """Valores y motivo. El registro completo está en la base."""
    after, before = event.after, event.before
    parts = []
    if "attribute_code" in after:
        old, new = (
            show_value(str(values["norm_value"])) if values.get("norm_value") else "pendiente"
            for values in (before, after)
        )
        parts.append(f"{field_name(after['attribute_code'], names)}: de {old} a {new}")
    if "category_code" in after:
        parts.append(CATEGORIES[Category(str(after["category_code"]))])
    if quantity := _number(after, "quantity_e3"):
        parts.append(show_quantity(quantity, Uom(str(after["uom"]))))
    if price := _number(after, "unit_price_e4"):
        parts.append(show_price(price, session.terms().currency))
    if (discount := _number(after, "discount_bp")) is not None:
        parts.append(show_percent(discount))
    if "billing" in after:
        parts.append(BILLINGS[Billing(str(after["billing"]))])
    if event.entity == "quote" and "status" in after:
        parts.append(QUOTE_STATUS[QuoteStatus(str(after["status"]))])
    if (total := _number(after, "total_minor")) is not None:
        parts.append(f"total {show_money(total)}")
    parts += [str(after[key]) for key in ("customer", "description") if after.get(key)]
    warnings = after.get("warnings")
    parts += [f"aviso: {warning}" for warning in warnings] if isinstance(warnings, list) else []
    parts += [str(after[key]) for key in ("reason", "justification") if after.get(key)]
    return " · ".join(parts)


def _number(values: Mapping[str, JsonValue], key: str) -> int | None:
    value = values.get(key)
    return value if isinstance(value, int) else None


# Del importe al documento -----------------------------------------------------------------------


def _trace(view: RequestView, line_no: int | None) -> None:
    if not view.quotes:
        return
    quote = view.quotes[0]
    st.subheader("Del importe al documento del cliente")
    st.caption(
        f"{quote.priced.quote_number} v{quote.priced.quote_version} · {QUOTE_STATUS[quote.status]}"
    )
    with session.database() as db:
        traces = load_trace(db, quote.quote_id)
    for trace in traces:
        if line_no is None or trace.line_no == line_no:
            _line(trace, quote.priced.currency, expanded=line_no is not None)


def _line(trace: LineTrace, currency: str, *, expanded: bool) -> None:
    amount = (
        "No cotizada" if trace.net_minor is None else f"{currency} {show_money(trace.net_minor)}"
    )
    with st.expander(f"Línea {trace.line_no}: {amount}", expanded=expanded):
        facts = []
        if trace.decision:
            label = ACTIONS.get(trace.decision, trace.decision)
            facts.append(("Decisión", f"{label}, {trace.decided_by}: {trace.justification}"))
        if trace.sku:
            verdict = VERDICTS[Verdict(trace.verdict)] if trace.verdict else ""
            facts.append(("Producto", f"{trace.sku} · {verdict}"))
        if facts:
            st.html(table(["Importe", "Se apoya en"], facts))
        st.html(
            table(
                ["Atributo", "Pedido", "Ofrecido", "Texto del cliente", "Origen"],
                [_step(step) for step in trace.steps],
            )
        )


def _step(step: TraceStep) -> tuple[str, ...]:
    origin = "–"
    if step.quote:
        place = show_position(step.page_no, step.sheet_name, step.row_no)
        origin = f"{step.filename or 'Correo'}, {place}" if place else "Escrito por una persona"
        if step.transcribed_by:
            origin += f" (transcrito por {step.transcribed_by})"
    return (
        step.attribute or "–",
        show_value(step.requested) if step.requested else "–",
        show_value(step.offered) if step.offered else "–",
        f"«{step.quote}»" if step.quote else "–",
        origin,
    )
