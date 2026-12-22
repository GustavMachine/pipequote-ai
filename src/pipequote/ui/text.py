"""Textos de las pantallas. No depende de Streamlit.

Todo lo que viene de un documento pasa por `plain` o por `html.escape`: un correo no debe poder
poner enlaces, imágenes ni formato en la interfaz.
"""

import html
import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal

from pydantic import JsonValue

from pipequote.contracts.documents import BlockLocation
from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    CheckResult,
    Currency,
    EquivalenceRelation,
    EquivalenceStatus,
    ExceptionCode,
    LineType,
    QuoteStatus,
    RequestStatus,
    RequirementKind,
    Role,
    Uom,
    Verdict,
    Verification,
)
from pipequote.contracts.matching import NormalizedLine
from pipequote.domain.display import UOM_LABELS, show_percent, show_scaled, show_value

ROLES = {
    Role.SALES: "Ejecutivo comercial",
    Role.TECHNICAL: "Técnico",
    Role.APPROVER: "Aprobador",
}
CATEGORIES = {
    Category.VALVE: "Válvula",
    Category.PIPE: "Tubería",
    Category.FLANGE: "Brida",
    Category.ELBOW: "Codo",
    Category.TEE: "Tee",
    Category.REDUCER: "Reducción",
}
REQUEST_STATUS = {
    RequestStatus.RECEIVED: "Con archivos por leer",
    RequestStatus.PARSED: "Leída, sin interpretar",
    RequestStatus.MANUAL_ENTRY: "Espera captura manual",
    RequestStatus.EXTRACTED: "Interpretada",
    RequestStatus.IN_REVIEW: "En revisión",
    RequestStatus.READY: "Lista para cotizar",
    RequestStatus.QUOTED: "Cotizada",
    RequestStatus.FAILED: "Sin contenido legible",
}
QUOTE_STATUS = {
    QuoteStatus.DRAFT: "Borrador",
    QuoteStatus.PENDING_APPROVAL: "Pendiente de aprobar",
    QuoteStatus.APPROVED: "Aprobada",
    QuoteStatus.REJECTED: "Rechazada",
    QuoteStatus.SUPERSEDED: "Reemplazada",
}
VERIFICATION = {
    Verification.VERIFIED: "✔ Verificado",
    Verification.INFERRED: "≈ Inferido",
    Verification.PENDING: "! Pendiente",
}
VERDICTS = {
    Verdict.EXACT: "✔ Exacto",
    Verdict.REVIEW_REQUIRED: "? Requiere revisión técnica",
    Verdict.INSUFFICIENT_DATA: "! Faltan datos",
    Verdict.INCOMPATIBLE: "✖ Incompatible",
}
CHECKS = {
    CheckResult.MATCH: "✔ Coincide",
    CheckResult.EQUIVALENT: "≈ Equivalencia aprobada",
    CheckResult.NOT_COMPARABLE: "? Sin equivalencia aprobada",
    CheckResult.MISMATCH: "✖ Distinto",
    CheckResult.UNKNOWN: "! Falta un dato",
}
REQUIREMENTS = {
    RequirementKind.CERTIFICATE: "Certificado",
    RequirementKind.TEST: "Prueba o ensayo",
    RequirementKind.COATING: "Pintura o recubrimiento",
    RequirementKind.TRANSPORT: "Transporte",
    RequirementKind.STANDARD: "Norma",
    RequirementKind.DELIVERY: "Plazo de entrega",
    RequirementKind.DISCOUNT_REQUEST: "Descuento solicitado",
    RequirementKind.OTHER: "Otro",
}
BILLINGS = {
    Billing.UNDECIDED: "Por decidir",
    Billing.INCLUDED: "Se cumple, incluido en el precio",
    Billing.CHARGED: "Se cumple con un servicio aparte",
    Billing.NOT_APPLICABLE: "No aplica",
}
RELATIONS = {
    EquivalenceRelation.EQUIVALENT: "Equivale",
    EquivalenceRelation.NOT_EQUIVALENT: "No equivale",
}
EQUIVALENCE_STATUS = {
    EquivalenceStatus.PROPOSED: "Propuesta",
    EquivalenceStatus.APPROVED: "Aprobada",
    EquivalenceStatus.RETIRED: "Retirada",
}
ACTIONS = {
    "RECEIVED": "Solicitud recibida",
    "DUPLICATE_RECEIVED": "Se recibió otra copia",
    "ASSIGN_CUSTOMER": "Cliente asignado",
    "TRANSCRIBE": "Texto transcrito",
    "REPLACE_FILE": "Archivo reemplazado",
    "DISMISS_READING_ISSUE": "Aviso de lectura descartado",
    "READ_WITHOUT_AI": "Leída con reglas, sin IA",
    "EXTRACTION_FAILED": "La interpretación no sirvió",
    "EVALUATED": "Interpretada y comparada con el catálogo",
    "CAPTURE_REQUEST": "Línea capturada a mano",
    "ADD_LINE": "Línea añadida a mano",
    "RESOLVED": "Aviso resuelto",
    "DISMISSED": "Aviso cerrado",
    "CORRECT_ATTRIBUTE": "Dato corregido",
    "CORRECT_CATEGORY": "Familia corregida",
    "CORRECT_QUANTITY": "Cantidad corregida",
    "REEVALUATE": "Línea comparada de nuevo",
    "RESOLVE_REQUIREMENT": "Requisito respondido",
    "SELECT_PRODUCT": "Producto elegido",
    "ACCEPT_SUBSTITUTE": "Alternativa aceptada",
    "REJECT_CANDIDATE": "Producto rechazado",
    "SET_PRICE": "Precio manual fijado",
    "SET_DISCOUNT": "Descuento de línea fijado",
    "SET_GLOBAL_DISCOUNT": "Descuento global fijado",
    "PROPOSE_EXCLUSION": "Exclusión propuesta",
    "DECLINE_EXCLUSION": "Exclusión rechazada",
    "EXCLUDE": "Línea excluida",
    "REOPEN": "Línea reincorporada",
    "PREPARE": "Cotización preparada",
    "APPROVE": "Cotización aprobada",
    "REJECT": "Cotización rechazada",
}
_FIELDS = {
    "quantity": "cantidad",
    "uom": "unidad",
    "category": "familia del producto",
    "catalog": "datos del producto en el catálogo",
    "item": "la partida entera",
    "requirement": "requisito",
    "description": "descripción",
}

# Streamlit enlaza direcciones aunque estén escapadas. Un carácter invisible lo impide.
_LINK = re.compile(r"(?<=@)|(?<=://)|(?<=www)(?=\.)", re.IGNORECASE)
_WORD_JOINER = "\u2060"
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()<>#+\-.!|~$:@&])")


# Texto no confiable -----------------------------------------------------------------------------


def plain(text: str) -> str:
    """Texto literal para los elementos de Streamlit que interpretan Markdown."""
    return _MARKDOWN.sub(r"\\\1", _LINK.sub(_WORD_JOINER, " ".join(text.split())))


def shorten(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def mark_quotes(text: str, quotes: Iterable[str], focus: str | None = None) -> str:
    """HTML del bloque con las citas resaltadas, y `focus` con más fuerza."""
    strength = [0] * len(text)
    for quote in filter(None, quotes):
        for match in re.finditer(re.escape(quote), text):
            level = 2 if quote == focus else 1
            for position in range(*match.span()):
                strength[position] = max(strength[position], level)
    pieces, start = [], 0
    for end in range(1, len(text) + 1):
        if end < len(text) and strength[end] == strength[start]:
            continue
        piece = html.escape(text[start:end])
        level = strength[start]
        pieces.append(f'<mark class="pq-{level}">{piece}</mark>' if level else piece)
        start = end
    return "".join(pieces)


def table(
    headers: Sequence[str], rows: Iterable[Sequence[str]], numeric: Iterable[int] = ()
) -> str:
    """Tabla HTML con todas las celdas escapadas. `numeric`: columnas alineadas a la derecha."""
    right = set(numeric)

    def cells(tag: str, values: Sequence[str]) -> str:
        return "".join(
            f'<{tag} class="{"pq-n" if i in right else ""}">{html.escape(value)}</{tag}>'
            for i, value in enumerate(values)
        )

    body = "".join(f"<tr>{cells('td', row)}</tr>" for row in rows)
    return (
        f'<div class="pq-scroll"><table class="pq"><thead><tr>{cells("th", headers)}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


# Datos ------------------------------------------------------------------------------------------


def show_quantity(quantity_e3: int | None, uom: Uom | None) -> str:
    quantity = "Cantidad pendiente," if quantity_e3 is None else show_scaled(quantity_e3, 3, 0)
    return f"{quantity} {'unidad pendiente' if uom is None else UOM_LABELS[uom]}"


def show_price(price_e4: int, currency: Currency) -> str:
    return f"{currency} {show_scaled(price_e4, 4, 2)}"


def show_place(location: BlockLocation) -> str:
    return show_position(location.page_no, location.sheet_name, location.row_no)


def show_position(page_no: int | None, sheet_name: str | None, row_no: int | None) -> str:
    parts = [f"Hoja {sheet_name}"] if sheet_name else []
    parts += [f"Pág. {page_no}"] if page_no else []
    parts += [f"Fila {row_no}"] if row_no else []
    return ", ".join(parts)


def line_title(line_no: int, line: NormalizedLine) -> str:
    return f"{line_no}. {shorten(line.description_raw)}"


def line_family(line: NormalizedLine) -> str:
    if line.line_type is LineType.SERVICE:
        return "Servicio"
    return CATEGORIES[line.category_code] if line.category_code else "Familia pendiente"


def read_decimal(text: str, places: int) -> int | None:
    """Número escrito por una persona como entero escalado: («38.5», 2) es 3850.

    Solo admite punto decimal. Con coma o separador de miles devuelve `None`: 1,200 puede ser mil
    doscientos o uno con dos.
    """
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]+)?", text.strip()):
        return None
    scaled = Decimal(text.strip()).scaleb(places)
    return int(scaled) if scaled == scaled.to_integral_value() else None


# Avisos -----------------------------------------------------------------------------------------


def field_name(field: object, names: Mapping[AttributeCode, str]) -> str:
    try:
        return names[AttributeCode(str(field))].lower()
    except ValueError:
        return _FIELDS.get(str(field), str(field))


def describe_issue(
    code: ExceptionCode, detail: Mapping[str, JsonValue], names: Mapping[AttributeCode, str]
) -> str:
    """Qué pasa y qué hace falta, en texto literal (sin escapar)."""
    match code:
        case ExceptionCode.MISSING_ATTRIBUTE:
            return "Falta: " + ", ".join(field_name(f, names) for f in _items(detail, "fields"))
        case ExceptionCode.SOURCE_CONFLICT:
            return "; ".join(_conflict(item, names) for item in _items(detail, "conflicts"))
        case ExceptionCode.REQUIREMENT_UNMET:
            wanted = ", ".join(f"«{item}»" for item in _items(detail, "requirements"))
            return f"El catálogo no permite comprobar: {wanted}"
        case ExceptionCode.EVIDENCE_NOT_FOUND:
            field = field_name(detail.get("field", "un dato"), names)
            return f"Se descartó {field} «{detail.get('value', '')}»: {detail.get('reason', '')}"
        case ExceptionCode.UNREFERENCED_ROW:
            # `value`, si está, es la frase; `text`, el bloque entero que la contiene.
            text = detail.get("value") or detail.get("text", "")
            return f"«{text}»: {detail.get('reason', '')}"
        case ExceptionCode.TECHNICAL_REVIEW:
            return "Ningún producto coincide en todo. Un técnico debe comparar las alternativas"
        case ExceptionCode.MULTIPLE_EXACT:
            return "Hay varios productos exactos. Hay que elegir uno"
        case ExceptionCode.NO_CANDIDATE:
            return "Ningún producto del catálogo es compatible con lo pedido"
        case ExceptionCode.NO_PRICE:
            return "No hay precio en la lista. Una persona debe fijarlo"
        case ExceptionCode.PRICE_EXPIRED:
            return f"El precio de lista venció el {detail.get('valid_to')}"
        case ExceptionCode.CURRENCY_MISMATCH:
            return f"El precio de lista está en {detail.get('currency')}. No se convierte solo"
        case ExceptionCode.UOM_MISMATCH:
            asked, sold = (_uom(detail.get(key)) for key in ("requested", "offered"))
            return f"Se pidió por {asked} y se vende por {sold}. Hay que confirmar la cantidad"
        case ExceptionCode.DISCOUNT_OVER_LIMIT:
            discount, limit = (_percent(detail.get(key)) for key in ("discount_bp", "limit_bp"))
            return f"Descuento de {discount}; el límite de quien lo fijó es {limit}"
        case ExceptionCode.STOCK_UNKNOWN:
            return "Sin dato reciente de existencias"
        case ExceptionCode.STOCK_INSUFFICIENT:
            available = detail.get("available_e3")
            amount = show_scaled(available, 3, 0) if isinstance(available, int) else "?"
            return f"Hay {amount} en almacén, menos de lo pedido"
        case ExceptionCode.EXTRACTION_INVALID:
            return "No se entendió ningún producto. Hay que escribir las líneas a mano"
        case _:
            return _reading(detail)


_PAGE_PREFIX = re.compile(r"^página \d+: ")


def _reading(detail: Mapping[str, JsonValue]) -> str:
    place = detail.get("location")
    where = show_place(BlockLocation.model_validate(place)) if place else ""
    origin = str(detail.get("filename") or "Cuerpo del correo") + (f", {where}" if where else "")
    problem = str(detail.get("detail", ""))
    if where:
        problem = _PAGE_PREFIX.sub("", problem)  # el lugar ya lo dice
    return f"{origin}: {problem}"


def _items(detail: Mapping[str, JsonValue], key: str) -> list[JsonValue]:
    value = detail.get(key)
    return value if isinstance(value, list) else []


def _conflict(item: JsonValue, names: Mapping[AttributeCode, str]) -> str:
    if not isinstance(item, dict):
        return ""
    values = " y ".join(
        show_value(str(value["norm_value"]))
        for value in _items(item, "values")
        if isinstance(value, dict)
    )
    return f"Los documentos se contradicen en {field_name(item['attribute_code'], names)}: {values}"


def _uom(value: object) -> str:
    return UOM_LABELS[Uom(str(value))] if value else "?"


def _percent(value: object) -> str:
    return show_percent(value) if isinstance(value, int) else "?"
