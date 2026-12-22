"""P2. El original del cliente frente a los datos extraídos."""

import streamlit as st

from pipequote.contracts.documents import DocumentBlock
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    ExceptionCode,
    LineType,
    LlmMode,
    RequestStatus,
    RequirementNature,
    SourceType,
    Uom,
    Verification,
)
from pipequote.contracts.matching import NormalizedAttribute
from pipequote.domain.display import UOM_LABELS, show_value
from pipequote.domain.review import CAN_CORRECT_DATA
from pipequote.services.common import ServiceError
from pipequote.services.evaluation import LineView
from pipequote.services.intake import (
    READING_CODES,
    dismiss_reading_issue,
    original_file,
    replace_file,
    transcribe,
)
from pipequote.services.review import correct_attribute, correct_category, correct_quantity
from pipequote.services.views import (
    DocumentView,
    Interpretation,
    IssueView,
    RequestView,
    RequirementView,
    attribute_names,
)
from pipequote.services.workspace import ReadingMode
from pipequote.ui import session
from pipequote.ui.line_form import capture_form
from pipequote.ui.text import (
    BILLINGS,
    CATEGORIES,
    REQUIREMENTS,
    VERIFICATION,
    describe_issue,
    line_family,
    mark_quotes,
    plain,
    read_decimal,
    show_place,
    show_quantity,
    table,
)

_PAGE_SIZE = 100
_HOW = {
    ReadingMode.RECORDED: (
        "Se buscará una respuesta guardada para estos documentos, sin usar la red."
    ),
    ReadingMode.LIVE: "Se enviará el texto de los documentos a OpenAI y se gastará saldo.",
    ReadingMode.RULES: (
        "Se leerán las tablas y las listas en este equipo, sin IA ni red. Lo que esté escrito en "
        "una frase no se entiende: se avisará para que lo escribas tú."
    ),
}
_WAITING = {RequestStatus.PARSED, RequestStatus.MANUAL_ENTRY}


def render() -> None:
    view = session.current_request("Lectura")
    with session.database() as db:
        names = attribute_names(db)
    _reading_issues(view, names)
    if view.status in _WAITING:
        _interpret(view)
    original, extracted = st.columns(2, gap="large")
    with extracted:
        line = _extracted(view, names) if view.lines else None
    with original:
        _original(view, line)
    _summary(view)


# Interpretación ---------------------------------------------------------------------------------


def _interpret(view: RequestView) -> None:
    unread = [i for i in view.blocking if i.code is not ExceptionCode.EXTRACTION_INVALID]
    if unread:
        st.info("Resuelve los avisos de lectura antes de interpretar la solicitud.")
        return
    workspace = session.workspace()
    if view.status is RequestStatus.PARSED:
        st.markdown(_HOW[workspace.mode])
        denied = session.only_for(CAN_CORRECT_DATA)
        if st.button(
            "Interpretar la solicitud", type="primary", disabled=denied is not None, help=denied
        ):
            session.act(
                lambda db, _: workspace.interpret(db, view.request_id),
                lambda outcome: (
                    "Solicitud interpretada y comparada con el catálogo"
                    if outcome.is_interpreted
                    else "No se entendió ningún producto: hay que escribir las líneas a mano"
                ),
            )
    with st.expander(
        "Escribir las líneas a mano", expanded=view.status is RequestStatus.MANUAL_ENTRY
    ):
        st.caption("Empieza por un producto. Después se añaden las demás líneas en Revisión.")
        capture_form(view)


def _author(interpretation: Interpretation | None) -> str:
    if interpretation is None:
        return "Líneas escritas por una persona"
    if interpretation.model is None:
        return "Leído con reglas, sin IA"
    if interpretation.is_handwritten:
        return "Respuesta de ejemplo preparada para la demostración, no por un modelo"
    if interpretation.mode is LlmMode.RECORDED:
        return f"Respuesta grabada de {interpretation.model}"
    cost = (interpretation.cost_usd_e6 or 0) / 1_000_000
    return f"Respuesta de {interpretation.model}, USD {cost:.4f}"


# Original ---------------------------------------------------------------------------------------


def _cited_by(view: RequestView) -> dict[str, int]:
    """Primera línea que cita cada bloque."""
    cited: dict[str, int] = {}
    for line in view.lines:
        for attribute in line.state.line.attributes:
            if attribute.block_id:
                cited.setdefault(attribute.block_id, line.state.line.line_id)
    return cited


def _original(view: RequestView, line: LineView | None) -> None:
    st.subheader("Original")
    documents = [document for document in view.documents if not document.is_replaced]
    if not documents:
        st.info("No se guardó ningún archivo legible.")
        return
    cited = _cited_by(view)
    by_id = {document.document_id: document for document in documents}
    _follow(line, by_id)
    chosen = st.segmented_control(
        "Documento",
        list(by_id),
        format_func=lambda number: plain(by_id[number].name or "Correo"),
        key="document",
        required=True,
        label_visibility="collapsed",
    )
    document = by_id[chosen or documents[0].document_id]
    _download(document)
    _blocks(document, line, cited)


def _download(document: DocumentView) -> None:
    """Para mirar lo que no se pudo leer, por ejemplo una página escaneada."""
    try:
        with session.database() as db:
            name, content = original_file(db, document.document_id, session.workspace().originals)
    except ServiceError as error:
        st.warning(plain(f"No se puede descargar: {error}."), icon=":material/warning:")
        return
    st.download_button(
        "Descargar el archivo del cliente",
        content,
        name,
        "application/octet-stream",
        on_click="ignore",
        type="tertiary",
        icon=":material/download:",
    )


def _follow(line: LineView | None, documents: dict[int, DocumentView]) -> None:
    """Al cambiar de línea o de dato se abre el documento del que salió."""
    datum = st.session_state.get("datum")
    target = (line.state.line.line_id if line else None, datum)
    if st.session_state.get("followed") == target and (
        st.session_state.get("document") in documents
    ):
        return
    st.session_state["followed"] = target
    attributes = line.state.line.attributes if line else []
    sources = [a.block_id for a in attributes if a.code == datum and a.block_id]
    sources = sources or [a.block_id for a in attributes if a.block_id]
    for number, document in documents.items():
        for position, block in enumerate(document.blocks):
            if block.block_id in sources:
                st.session_state["document"] = number
                st.session_state[f"blocks-{number}"] = position // _PAGE_SIZE + 1
                return
    st.session_state["document"] = next(iter(documents))


def _blocks(document: DocumentView, line: LineView | None, cited: dict[str, int]) -> None:
    pages = -(-len(document.blocks) // _PAGE_SIZE)
    page = 1
    if pages > 1:
        page = st.pagination(pages, key=f"blocks-{document.document_id}")
    start = (page - 1) * _PAGE_SIZE
    for block in document.blocks[start : start + _PAGE_SIZE]:
        _block(block, line, cited)


def _block(block: DocumentBlock, line: LineView | None, cited: dict[str, int]) -> None:
    attributes = line.state.line.attributes if line else []
    here = [a.quote for a in attributes if a.block_id == block.block_id and a.quote]
    focus = next(
        (
            a.quote
            for a in attributes
            if a.block_id == block.block_id and a.code == st.session_state.get("datum")
        ),
        None,
    )
    place, text = st.columns([1, 3], vertical_alignment="top")
    label = show_place(block.location)
    if block.block_id in cited:
        place.button(
            label,
            key=f"block-{block.block_id}",
            type="tertiary",
            help="Ver qué se extrajo de aquí",
            on_click=session.select_line,
            args=(cited[block.block_id],),
        )
    else:
        place.caption(plain(label))
    text.html(f'<div class="pq-block">{mark_quotes(block.text, here, focus)}</div>')
    if block.transcribed_by:
        text.caption("Escrito por una persona a la vista del original")


# Datos extraídos --------------------------------------------------------------------------------


def _extracted(view: RequestView, names: dict[AttributeCode, str]) -> LineView | None:
    st.subheader("Datos extraídos")
    st.caption(plain(_author(view.interpretation)))
    line = session.choose_line(view, "reading")
    if line is None:
        return None
    item = line.state.line
    st.markdown(
        f"**{line_family(item)}** · {plain(show_quantity(item.quantity_e3, item.uom))}"
        + (
            f" · escrito «{plain(' '.join(filter(None, (item.quantity_raw, item.uom_raw))))}»"
            if item.quantity_raw
            else ""
        )
    )
    with st.container(gap=None):
        for attribute in item.attributes:
            _datum(attribute, names)
    if item.line_type is LineType.PRODUCT:
        _corrections(line, names)
    else:
        with st.expander("Corregir la cantidad"):
            _quantity_form(line)
    return line


def _datum(attribute: NormalizedAttribute, names: dict[AttributeCode, str]) -> None:
    name, value, status = st.columns([2, 2, 2], vertical_alignment="center")
    if attribute.quote:
        if name.button(
            names[attribute.code],
            key=f"datum-{attribute.code}",
            type="tertiary",
            help="Resaltar su origen",
        ):
            st.session_state["datum"] = attribute.code
    else:
        name.markdown(names[attribute.code])
    value.markdown(plain(show_value(attribute.norm_value) if attribute.norm_value else "–"))
    origin = {
        SourceType.USER: "corregido por una persona",
        SourceType.RULE: "deducido por una regla",
    }.get(attribute.source_type)
    if origin is None and attribute.verification is not Verification.VERIFIED:
        origin = f"escrito «{plain(attribute.raw_value or '')}»"
    status.markdown(plain(VERIFICATION[attribute.verification]) + (f", {origin}" if origin else ""))


def _corrections(line: LineView, names: dict[AttributeCode, str]) -> None:
    line_id, item, terms = line.state.line.line_id, line.state.line, session.terms()
    with st.expander("Corregir un dato"), st.form(session.key("fix", line_id), border=False):
        code = st.selectbox("Dato", [*AttributeCode], index=0, format_func=lambda c: names[c])
        value = st.text_input("Valor correcto", help='Por ejemplo: 4", CL150, SCH 40, A106 Gr.B')
        reason = st.text_input("Motivo")
        if session.submit("Corregir", CAN_CORRECT_DATA):
            session.act(
                lambda db, actor: correct_attribute(db, line_id, code, value, terms, actor, reason),
                f"Se corrigió {names[code].lower()} y se volvió a comparar la línea",
            )
    with st.expander("Corregir la cantidad"):
        _quantity_form(line)
    with st.expander("Corregir la familia"), st.form(session.key("family", line_id), border=False):
        families = list(Category)
        category = st.selectbox(
            "Familia",
            families,
            index=families.index(item.category_code) if item.category_code else 0,
            format_func=lambda c: CATEGORIES[c],
        )
        reason = st.text_input("Motivo")
        if session.submit("Cambiar familia", CAN_CORRECT_DATA):
            session.act(
                lambda db, actor: correct_category(db, line_id, category, terms, actor, reason),
                "Se cambió la familia y se volvió a comparar la línea",
            )


def _quantity_form(line: LineView) -> None:
    line_id, item, terms = line.state.line.line_id, line.state.line, session.terms()
    with st.form(session.key("quantity", line_id), border=False):
        text = st.text_input("Cantidad", help="Con punto decimal y sin separador de miles")
        units = list(Uom)
        uom = st.selectbox(
            "Unidad",
            units,
            index=units.index(item.uom) if item.uom else 0,
            format_func=lambda u: UOM_LABELS[u],
        )
        reason = st.text_input("Motivo")
        if session.submit("Guardar cantidad", CAN_CORRECT_DATA):
            quantity = read_decimal(text, 3)
            if quantity is None:
                session.show_problem("escribe la cantidad con punto decimal, por ejemplo 12.5")
                return
            session.act(
                lambda db, actor: correct_quantity(
                    db, line_id, quantity, uom, terms, actor, reason
                ),
                f"Cantidad guardada: {show_quantity(quantity, uom)}",
            )


def _summary(view: RequestView) -> None:
    if not view.lines:
        return
    if view.requirements:
        st.subheader("Requisitos")
        rows = [
            (
                REQUIREMENTS[item.kind],
                item.description,
                ", ".join(map(str, item.line_nos)) or "–",
                _attention(item),
            )
            for item in view.requirements
        ]
        st.html(table(["Tipo", "Texto del cliente", "Líneas", "Cómo se atiende"], rows))
    skipped = sum(issue.code is ExceptionCode.UNREFERENCED_ROW for issue in view.issues)
    st.caption(
        f"Líneas: {len(view.lines)} · Requisitos: {len(view.requirements)} · "
        f"Fragmentos sin interpretar: {skipped}"
    )


def _attention(item: RequirementView) -> str:
    """Dónde se atiende el requisito."""
    if item.nature is RequirementNature.SERVICE:
        return "Se cotiza en una línea aparte"
    if item.nature is RequirementNature.COMMERCIAL:
        return "Informativo: no se aplica solo"
    if item.attribute_code:
        return "Se compara con el catálogo"
    return "Lo responde un técnico en Revisión" if item.needs_answer else BILLINGS[item.billing]


# Avisos de lectura ------------------------------------------------------------------------------


def _reading_issues(view: RequestView, names: dict[AttributeCode, str]) -> None:
    issues = [issue for issue in view.issues if issue.code in READING_CODES]
    if issues:
        st.subheader("Avisos de lectura")
    for issue in issues:
        _reading_issue(issue, view, names)


def _reading_issue(issue: IssueView, view: RequestView, names: dict[AttributeCode, str]) -> None:
    number = issue.exception_id
    weight = "Bloquea" if issue.policy.is_blocking else "Informativo"
    with st.container(border=True):
        st.markdown(f"**{issue.policy.label.capitalize()}** · {weight}")
        st.markdown(plain(describe_issue(issue.code, issue.detail, names)))
        can_change = not view.lines and issue.policy.is_blocking
        options = ["Descartar"]
        if can_change:
            options = ["Transcribir", "Reemplazar el archivo", "Descartar"]
        with st.expander("Resolver"):
            way = st.radio("Salida", options, key=f"way-{number}", horizontal=True)
            with st.form(session.key("issue", number, way), border=False):
                _resolution(number, way)


def _resolution(number: int, way: str) -> None:
    text, file = "", None
    if way == "Transcribir":
        text = st.text_area("Texto del original, una línea por fila")
    elif way == "Reemplazar el archivo":
        file = st.file_uploader("Copia legible", type=["pdf", "xlsx", "csv", "txt"])
    reason = st.text_input("Motivo")
    if not session.submit(way, CAN_CORRECT_DATA):
        return
    if way == "Transcribir":
        session.act(lambda db, actor: transcribe(db, number, text, actor, reason), "Texto añadido")
    elif way == "Descartar":
        session.act(
            lambda db, actor: dismiss_reading_issue(db, number, actor, reason), "Aviso cerrado"
        )
    elif file is None:
        session.show_problem("falta elegir el archivo")
    else:
        originals = session.workspace().originals
        session.act(
            lambda db, actor: replace_file(
                db, number, file.name, file.getvalue(), originals, actor, reason
            ),
            "Archivo reemplazado",
        )
