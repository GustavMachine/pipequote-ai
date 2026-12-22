"""P4. Lo pedido frente a lo ofrecido, atributo por atributo."""

import streamlit as st

from pipequote.contracts.enums import (
    AttributeCode,
    CheckResult,
    DecisionType,
    EquivalenceRelation,
    PriceStatus,
    StockStatus,
    Verdict,
)
from pipequote.domain.display import show_scaled, show_value
from pipequote.domain.review import CAN_CORRECT_DATA, DECISION_ROLES, selected_candidate
from pipequote.services.equivalences import propose_equivalence
from pipequote.services.evaluation import LineView
from pipequote.services.review import record_decision
from pipequote.services.views import CandidateView, CheckRow, load_comparison
from pipequote.ui import session
from pipequote.ui.text import CHECKS, RELATIONS, VERDICTS, plain, show_price, show_quantity, table


def render() -> None:
    view = session.current_request("Comparación técnica")
    chooser, detail = st.columns([2, 3], gap="large")
    with chooser:
        line = session.choose_line(view, "comparison", _state, products_only=True)
    if line is None:
        st.info("No hay productos que comparar.")
        return
    with session.database() as db:
        candidates = load_comparison(db, line)
    with detail:
        _candidates(line, candidates)


def _state(line: LineView) -> str:
    if line.state.is_excluded:
        return "– Excluida"
    product = selected_candidate(line.state)
    if product is not None:
        return "✔ Con producto"
    possible = sum(c.verdict is not Verdict.INCOMPATIBLE for c in line.state.candidates)
    if possible == 0:
        return "✖ Sin candidatos compatibles"
    return f"✖ {possible} {'candidato' if possible == 1 else 'candidatos'} por comparar"


def _candidates(line: LineView, candidates: list[CandidateView]) -> None:
    item = line.state.line
    st.subheader(f"Línea {line.line_no}")
    st.markdown(
        f"{plain(item.description_raw)} · {plain(show_quantity(item.quantity_e3, item.uom))}"
    )
    if not candidates:
        st.info(
            "No hay candidatos: falta la familia o el diámetro, o el catálogo no tiene ninguno."
        )
        return
    best = candidates[0].state.verdict
    tied = [c for c in candidates if _level(c) == _level(candidates[0])]
    hide = False
    if best is not Verdict.INCOMPATIBLE:
        hide = not st.checkbox("Mostrar también los incompatibles", key=f"all-{item.line_id}")
    shown = [c for c in candidates if not hide or c.state.verdict is not Verdict.INCOMPATIBLE]
    by_id = {candidate.state.candidate_id: candidate for candidate in shown}
    product = selected_candidate(line.state)
    if product is not None and product.candidate_id in by_id:
        start: int | None = list(by_id).index(product.candidate_id)
    else:
        # Con un empate no se sugiere ninguno: aceptar el primero sería elegir por inercia.
        start = 0 if len(tied) == 1 else None
    if best is Verdict.INCOMPATIBLE:
        st.warning("Ningún producto del catálogo cumple lo pedido.")
    elif start is None:
        _tie(tied)
    chosen = st.selectbox(
        f"Candidato ({len(shown)})",
        list(by_id),
        index=start,
        placeholder="Elige uno para compararlo",
        format_func=lambda number: f"{by_id[number].sku} · {VERDICTS[by_id[number].state.verdict]}",
        key=f"candidate-{item.line_id}",
    )
    if chosen is not None:
        _candidate(line, by_id[chosen])


def _differences(candidate: CandidateView) -> list[CheckRow]:
    settled = {CheckResult.MATCH, CheckResult.EQUIVALENT}
    return [check for check in candidate.checks if check.result not in settled]


def _level(candidate: CandidateView) -> tuple[Verdict, int]:
    return candidate.state.verdict, len(_differences(candidate))


def _tie(tied: list[CandidateView]) -> None:
    st.info(f"{len(tied)} candidatos empatan: el catálogo no permite preferir uno.")
    rows = [
        (
            candidate.sku,
            "; ".join(
                f"{check.attribute_name}: {show_value(check.offered) if check.offered else '–'}"
                for check in _differences(candidate)
            )
            or "Coinciden todos los atributos",
            _price(candidate),
            _stock(candidate),
        )
        for candidate in tied
    ]
    st.html(table(["Producto", "Por decidir", "Precio", "Disponibilidad"], rows))


def _candidate(line: LineView, candidate: CandidateView) -> None:
    state = candidate.state
    stamp = " · Sintético" if candidate.is_synthetic else ""
    st.markdown(f"**{plain(candidate.sku)}** · {plain(VERDICTS[state.verdict])}{stamp}")
    st.caption(plain(state.description))
    rows = [
        (
            check.attribute_name,
            _requested(check),
            show_value(check.offered) if check.offered else "–",
            CHECKS[check.result]
            + (f" (n.º {check.equivalence_id})" if check.equivalence_id else ""),
        )
        for check in candidate.checks
    ]
    st.html(table(["Atributo", "Pedido", "Ofrecido", "Resultado"], rows))
    st.caption("Solo compara atributos. No evalúa presión, temperatura ni fluido.")
    st.markdown(plain(f"{_price(candidate)} · {_stock(candidate)}"))
    _decide(line, candidate)
    _propose(candidate)


def _requested(check: CheckRow) -> str:
    if check.requested is None:
        return f"«{check.raw_value}» sin interpretar" if check.raw_value else "–"
    shown = show_value(check.requested)
    return f"{shown} (≈ inferido de «{check.raw_value}»)" if check.is_inferred else shown


def _price(candidate: CandidateView) -> str:
    price = candidate.state.price
    if price.status is PriceStatus.MISSING or price.unit_price_e4 is None or not price.currency:
        return "Sin precio de lista"
    shown = show_price(price.unit_price_e4, price.currency)
    if price.status is PriceStatus.EXPIRED:
        return f"Precio de lista vencido: {shown}"
    return f"Precio de lista: {shown}"


def _stock(candidate: CandidateView) -> str:
    stock = candidate.state.stock
    if stock.status is not StockStatus.KNOWN or stock.quantity_e3 is None:
        return "Disponibilidad por confirmar"
    return f"En almacén: {show_scaled(stock.quantity_e3, 3, 0)}"


def _decide(line: LineView, candidate: CandidateView) -> None:
    state, line_id = candidate.state, line.state.line.line_id
    terms = session.terms()
    if line.state.is_excluded:
        st.info("La línea está excluida. Hay que reincorporarla en Revisión para decidir.")
        return
    if state.is_rejected:
        st.info("Este candidato ya fue rechazado.")
        return
    if line.state.chosen_candidate_id == state.candidate_id:
        st.success("Es el producto elegido para esta línea.")
    choice = {
        Verdict.EXACT: (DecisionType.SELECT_PRODUCT, "Elegir este producto"),
        Verdict.REVIEW_REQUIRED: (DecisionType.ACCEPT_SUBSTITUTE, "Aceptar para esta línea"),
    }.get(state.verdict)
    if choice is None:
        st.caption(
            "Con datos pendientes no se puede elegir: corrígelos en Lectura."
            if state.verdict is Verdict.INSUFFICIENT_DATA
            else "Un producto incompatible no se puede aceptar."
        )
        return
    with st.form(session.key("decide", state.candidate_id)):
        reason = st.text_input("Motivo")
        accept, reject = st.columns(2)
        with accept:
            accepted = session.submit(choice[1], DECISION_ROLES[choice[0]], primary=True)
        with reject:
            rejected = session.submit("Rechazar", DECISION_ROLES[DecisionType.REJECT_CANDIDATE])
    if accepted or rejected:
        kind = choice[0] if accepted else DecisionType.REJECT_CANDIDATE
        session.act(
            lambda db, actor: record_decision(
                db, line_id, kind, terms, actor, reason, candidate_id=state.candidate_id
            ),
            f"{candidate.sku}: {'elegido para esta línea' if accepted else 'rechazado'}",
        )


def _propose(candidate: CandidateView) -> None:
    """Es una decisión distinta de aceptar la sustitución: solo propone."""
    open_checks = {
        check.attribute_code: check
        for check in candidate.checks
        if check.result is CheckResult.NOT_COMPARABLE
    }
    if not open_checks:
        return
    with (
        st.expander("Proponer una equivalencia general"),
        st.form(session.key("equivalence", candidate.state.candidate_id), border=False),
    ):
        st.caption("No tendrá efecto hasta que un técnico la apruebe en Equivalencias.")

        def label(code: AttributeCode) -> str:
            check = open_checks[code]
            values = [show_value(value) if value else "–" for value in _pair(check)]
            return f"{check.attribute_name}: pedido {values[0]}, ofrecido {values[1]}"

        code = st.selectbox("Valores", list(open_checks), format_func=label)
        relation = st.selectbox(
            "Relación", [*EquivalenceRelation], index=0, format_func=lambda item: RELATIONS[item]
        )
        size = st.checkbox("Solo para este diámetro", value=True)
        source = st.text_input("Norma, edición y cláusula que lo sustenta")
        if session.submit("Proponer", CAN_CORRECT_DATA):
            requested, offered = _pair(open_checks[code])
            nps = [
                check.offered
                for check in candidate.checks
                if check.attribute_code is AttributeCode.NPS and check.offered
            ]
            session.act(
                lambda db, actor: propose_equivalence(
                    db,
                    code,
                    requested or "",
                    offered or "",
                    relation,
                    source,
                    actor,
                    sizes=nps if size else (),
                ),
                lambda number: f"Equivalencia n.º {number} propuesta",
            )


def _pair(check: CheckRow) -> tuple[str | None, str | None]:
    return check.requested, check.offered
