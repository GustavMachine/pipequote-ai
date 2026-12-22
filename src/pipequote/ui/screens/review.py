"""P3. Excepciones y decisiones por línea."""

import streamlit as st

from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    DecisionType,
    ExceptionCode,
    LineType,
    RequirementKind,
)
from pipequote.domain.display import show_percent
from pipequote.domain.review import (
    CAN_APPROVE,
    CAN_CONFIRM_REQUIREMENT,
    CAN_CORRECT_DATA,
    CAN_PROPOSE_EXCLUSION,
    CAN_SET_AMOUNTS,
    selected_candidate,
)
from pipequote.services.capture import settle_extraction_issue
from pipequote.services.evaluation import LineView
from pipequote.services.intake import READING_CODES
from pipequote.services.review import (
    decline_exclusion,
    propose_exclusion,
    record_decision,
    reopen_line,
    resolve_requirement,
    set_global_discount,
)
from pipequote.services.views import IssueView, RequestView, RequirementView, attribute_names
from pipequote.ui import session
from pipequote.ui.line_form import capture_form
from pipequote.ui.text import (
    ACTIONS,
    BILLINGS,
    REQUIREMENTS,
    ROLES,
    describe_issue,
    line_family,
    plain,
    read_decimal,
    show_price,
    show_quantity,
)

_EXTRACTION = {ExceptionCode.EVIDENCE_NOT_FOUND, ExceptionCode.UNREFERENCED_ROW}
_READ_FIRST = {
    ExceptionCode.MISSING_ATTRIBUTE,
    ExceptionCode.SOURCE_CONFLICT,
    ExceptionCode.UOM_MISMATCH,
}
_COMPARE = {
    ExceptionCode.TECHNICAL_REVIEW,
    ExceptionCode.MULTIPLE_EXACT,
    ExceptionCode.NO_CANDIDATE,
}


def render() -> None:
    view = session.current_request("Revisión")
    if not view.lines:
        st.info("La solicitud todavía no se ha interpretado.")
        if st.button("Ir a Lectura"):
            session.go("lectura")
        return
    with session.database() as db:
        names = attribute_names(db)
    _progress(view)
    for issue in view.issues_of(None):
        _issue(issue, view, names)
    _requirements(view)
    chooser, detail = st.columns([2, 3], gap="large")
    with chooser:
        line = session.choose_line(view, "review", lambda item: _state(view, item))
        with st.expander("Añadir una línea a mano"):
            capture_form(view)
        _global_discount(view)
    if line is not None:
        with detail:
            _line(view, line, names)


def _progress(view: RequestView) -> None:
    role = session.person().role
    if view.blocking:
        count = len(view.blocking)
        mine = sum(issue.policy.owner is role for issue in view.blocking)
        shown = "**1 bloqueo** impide" if count == 1 else f"**{count} bloqueos** impiden"
        st.markdown(f"{shown} cotizar. Como {ROLES[role].lower()} te corresponden: {mine}.")
    if view.proposals:
        st.markdown(f"Exclusiones propuestas que debe decidir un aprobador: {len(view.proposals)}.")
    if view.blocking or view.proposals:
        return
    st.success("No queda ningún bloqueo.", icon=":material/check:")
    if st.button("Ir a Cotización", type="primary"):
        session.go("cotizacion")


def _state(view: RequestView, line: LineView) -> str:
    if line.state.is_excluded:
        return "– Excluida"
    blocking = sum(i.policy.is_blocking for i in view.issues_of(line.state.line.line_id))
    if blocking:
        return f"✖ {blocking} por resolver"
    return "✔ Lista"


# Solicitud completa -----------------------------------------------------------------------------


def _requirements(view: RequestView) -> None:
    for item in view.requirements:
        if item.kind is RequirementKind.DISCOUNT_REQUEST:
            st.info(f"El cliente pide: «{plain(item.description)}». No se aplica solo.")
        if item.needs_answer:
            _requirement(item)


def _requirement(item: RequirementView) -> None:
    number, terms = item.requirement_id, session.terms()
    with st.container(border=True):
        lines = ", ".join(map(str, item.line_nos)) or "ninguna"
        st.markdown(f"**{REQUIREMENTS[item.kind]}**: «{plain(item.description)}» · líneas: {lines}")
        with st.form(session.key("requirement", number), border=False):
            billing = st.selectbox(
                "¿Cómo se atiende?",
                [Billing.INCLUDED, Billing.CHARGED, Billing.NOT_APPLICABLE],
                format_func=lambda option: BILLINGS[option],
            )
            reason = st.text_input("Motivo")
            if session.submit("Responder", CAN_CONFIRM_REQUIREMENT):
                session.act(
                    lambda db, actor: resolve_requirement(
                        db, number, billing, terms, actor, reason
                    ),
                    "Requisito respondido",
                )


def _global_discount(view: RequestView) -> None:
    with (
        st.expander(f"Descuento global: {show_percent(view.global_discount_bp)}"),
        st.form(session.key("global"), border=False),
    ):
        text = st.text_input("Descuento sobre el subtotal, en %")
        reason = st.text_input("Motivo")
        if not session.submit("Fijar descuento global", CAN_SET_AMOUNTS):
            return
        discount = read_decimal(text, 2)
        if discount is None:
            session.show_problem("escribe el porcentaje con punto decimal, por ejemplo 2.5")
            return
        terms = session.terms()
        session.act(
            lambda db, actor: set_global_discount(
                db, view.request_id, discount, terms, actor, reason
            ),
            f"Descuento global fijado: {show_percent(discount)}",
        )


def _issue(issue: IssueView, view: RequestView, names: dict[AttributeCode, str]) -> None:
    number, terms = issue.exception_id, session.terms()
    with st.container(border=True):
        owner = ROLES[issue.policy.owner]
        weight = f"✖ Bloquea · {owner}" if issue.policy.is_blocking else "Informativo"
        st.markdown(f"**{issue.policy.label.capitalize()}** · {weight}")
        st.markdown(plain(describe_issue(issue.code, issue.detail, names)))
        if issue.code in READING_CODES:
            if st.button("Ver en Lectura", key=f"read-{number}"):
                session.go("lectura")
        elif issue.code in _READ_FIRST:
            if st.button("Corregir en Lectura", key=f"fix-{number}"):
                session.go("lectura")
        elif issue.code in _COMPARE:
            if st.button("Comparar alternativas", key=f"compare-{number}"):
                session.go("comparacion")
        elif issue.code in _EXTRACTION:
            if issue.code is ExceptionCode.UNREFERENCED_ROW:
                with st.expander("Añadir la línea que falta"):
                    capture_form(view, resolves=number)
            with st.expander("Cerrar el aviso"), st.form(session.key("settle", number)):
                st.caption("Ya lo revisé contra el original: no aplica o ya está corregido.")
                reason = st.text_input("Motivo")
                if session.submit("Cerrar aviso", CAN_CORRECT_DATA):
                    session.act(
                        lambda db, actor: settle_extraction_issue(db, number, terms, actor, reason),
                        "Aviso cerrado",
                    )


# Una línea --------------------------------------------------------------------------------------


def _line(view: RequestView, line: LineView, names: dict[AttributeCode, str]) -> None:
    item, line_id = line.state.line, line.state.line.line_id
    st.subheader(f"Línea {line.line_no}")
    st.markdown(plain(item.description_raw))
    st.caption(f"{line_family(item)} · {plain(show_quantity(item.quantity_e3, item.uom))}")
    product = selected_candidate(line.state)
    if product is not None and not line.state.is_excluded:
        how = "elegido por una persona" if line.state.chosen_candidate_id else "único exacto"
        st.markdown(f"Producto ({how}): {plain(product.description)}")
    for issue in view.issues_of(line_id):
        _issue(issue, view, names)
    if line.state.is_excluded:
        _reopen(line)
    else:
        if proposal := view.proposals.get(line_id):
            _proposal(line_id, proposal)
        if product is not None or item.line_type is LineType.SERVICE:
            _amounts(line)
        _exclude(line_id, has_proposal=line_id in view.proposals)
    if line.decisions:
        st.markdown("**Decisiones vigentes**")
        for decision in line.decisions:
            amount = _amount(decision.unit_price_e4, decision.discount_bp)
            label = f"{ACTIONS[decision.decision_type]}{amount}"
            st.markdown(f"- {label}: {plain(decision.justification)}")


def _amount(price_e4: int | None, discount_bp: int | None) -> str:
    if price_e4 is not None:
        return f" ({plain(show_price(price_e4, session.terms().currency))})"
    return f" ({show_percent(discount_bp)})" if discount_bp is not None else ""


def _amounts(line: LineView) -> None:
    line_id, terms = line.state.line.line_id, session.terms()
    needs_price = any(finding.code is ExceptionCode.NO_PRICE for finding in line.findings)
    with (
        st.expander("Fijar un precio manual", expanded=needs_price),
        st.form(session.key("price", line_id), border=False),
    ):
        text = st.text_input(f"Precio unitario en {terms.currency}, sin IGV")
        reason = st.text_input("Motivo")
        if session.submit("Fijar precio", CAN_SET_AMOUNTS):
            price = read_decimal(text, 4)
            if not price:
                session.show_problem("escribe el precio con punto decimal, por ejemplo 380.00")
            else:
                session.act(
                    lambda db, actor: record_decision(
                        db,
                        line_id,
                        DecisionType.SET_PRICE,
                        terms,
                        actor,
                        reason,
                        unit_price_e4=price,
                    ),
                    f"Precio fijado: {show_price(price, terms.currency)}",
                )
    with (
        st.expander("Fijar un descuento de línea"),
        st.form(session.key("discount", line_id), border=False),
    ):
        text = st.text_input("Descuento, en %")
        reason = st.text_input("Motivo")
        if session.submit("Fijar descuento", CAN_SET_AMOUNTS):
            discount = read_decimal(text, 2)
            if discount is None or discount > 10_000:
                session.show_problem("escribe un porcentaje entre 0 y 100, por ejemplo 2.5")
            else:
                session.act(
                    lambda db, actor: record_decision(
                        db,
                        line_id,
                        DecisionType.SET_DISCOUNT,
                        terms,
                        actor,
                        reason,
                        discount_bp=discount,
                    ),
                    f"Descuento fijado: {show_percent(discount)}",
                )


def _exclude(line_id: int, *, has_proposal: bool) -> None:
    terms = session.terms()
    if session.allowed(CAN_APPROVE):
        with (
            st.expander("Excluir de la cotización", expanded=has_proposal),
            st.form(session.key("exclude", line_id), border=False),
        ):
            reason = st.text_input("Motivo", help="El cliente lo leerá en la cotización")
            if session.submit("Excluir línea", CAN_APPROVE):
                session.act(
                    lambda db, actor: record_decision(
                        db, line_id, DecisionType.EXCLUDE, terms, actor, reason
                    ),
                    "Línea excluida. Figurará como no cotizada, con su motivo",
                )
    elif not has_proposal:
        with (
            st.expander("Proponer que no se cotice"),
            st.form(session.key("propose", line_id), border=False),
        ):
            reason = st.text_input("Motivo")
            if session.submit("Proponer exclusión", CAN_PROPOSE_EXCLUSION):
                session.act(
                    lambda db, actor: propose_exclusion(db, line_id, actor, reason),
                    "Propuesta enviada al aprobador",
                )


def _proposal(line_id: int, justification: str) -> None:
    st.warning(f"Se propone no cotizar esta línea: {plain(justification)}")
    if not session.allowed(CAN_APPROVE):
        st.caption("Decide el aprobador.")
        return
    with (
        st.expander("Mantener la línea"),
        st.form(session.key("decline", line_id), border=False),
    ):
        reason = st.text_input("Motivo")
        if session.submit("Rechazar propuesta", CAN_APPROVE):
            session.act(
                lambda db, actor: decline_exclusion(db, line_id, actor, reason),
                "Propuesta rechazada: la línea se mantiene",
            )


def _reopen(line: LineView) -> None:
    line_id, terms = line.state.line.line_id, session.terms()
    st.info("Esta línea figura en la cotización como no cotizada.")
    with st.form(session.key("reopen", line_id), border=False):
        reason = st.text_input("Motivo")
        if session.submit("Reincorporar línea", CAN_APPROVE):
            session.act(
                lambda db, actor: reopen_line(db, line_id, terms, actor, reason),
                "Línea reincorporada",
            )
