"""Lista de productos en Excel: la plantilla y su lectura, sin interpretar las descripciones."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from zipfile import BadZipFile

import xlsxwriter
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from pipequote.contracts.enums import Currency, Uom
from pipequote.domain.normalization.values import clean, parse_uom

_HEADERS = {
    "sku": ("código", "codigo", "cod.", "sku", "código de producto"),
    "description": ("descripción", "descripcion", "producto", "detalle"),
    "uom": ("unidad", "und", "und.", "um", "u.m."),
    "price": ("precio", "precio unitario", "p. unitario", "p. unit.", "precio sin igv"),
    "currency": ("moneda",),
    "valid_to": ("válido hasta", "valido hasta", "vigencia", "vence"),
    "stock": ("stock", "existencia", "existencias", "disponible"),
    "brand": ("marca",),
}
_FIELD = {alias: name for name, aliases in _HEADERS.items() for alias in aliases}
_REQUIRED = {"sku": "Código", "description": "Descripción", "uom": "Unidad"}
_CURRENCIES = {
    "usd": Currency.USD,
    "us$": Currency.USD,
    "$": Currency.USD,
    "dólares": Currency.USD,
    "dolares": Currency.USD,
    "pen": Currency.PEN,
    "s/": Currency.PEN,
    "s/.": Currency.PEN,
    "soles": Currency.PEN,
}
_HEADER_SEARCH = 15
MAX_PRODUCTS = 20_000


class CatalogFileError(ValueError):
    """El archivo no se puede usar. El mensaje está redactado para la persona."""


@dataclass(frozen=True)
class ProductRow:
    """Una fila tal como está escrita. `extra`: columnas con el nombre de un atributo técnico."""

    row_no: int
    sku: str
    description: str
    uom: Uom
    brand: str | None
    price_e4: int | None
    currency: Currency | None
    valid_to: date | None
    stock_e3: int | None
    extra: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RowProblem:
    row_no: int
    text: str


def read_products(
    content: bytes, attribute_names: Sequence[str]
) -> tuple[list[ProductRow], list[RowProblem]]:
    """Primera hoja del libro. Una fila con un dato que no se entiende no se carga: se explica."""
    try:
        sheet = load_workbook(BytesIO(content), data_only=True, read_only=True).worksheets[0]
        rows = [list(row) for row in sheet.iter_rows(max_row=MAX_PRODUCTS + 50, values_only=True)]
    except (BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as error:
        raise CatalogFileError("no se puede leer: tiene que ser un Excel .xlsx") from error
    if len(rows) == MAX_PRODUCTS + 50:
        raise CatalogFileError(f"supera el límite de {MAX_PRODUCTS} productos")
    technical = {clean(name): name for name in attribute_names}
    header_at, columns = _find_header(rows, technical)
    products: list[ProductRow] = []
    problems: list[RowProblem] = []
    seen: dict[str, int] = {}
    for row_no, row in enumerate(rows[header_at + 1 :], start=header_at + 2):
        cells = {
            name: row[i] for i, name in columns.items() if i < len(row) and _text(row[i]) != ""
        }
        if not cells:
            continue
        try:
            product = _product(row_no, cells)
            if (first := seen.setdefault(product.sku, row_no)) != row_no:
                raise _RowError(f"el código {product.sku} ya está en la fila {first}")
            products.append(product)
        except _RowError as error:
            problems.append(RowProblem(row_no, str(error)))
    return products, problems


class _RowError(ValueError):
    pass


def _find_header(
    rows: Sequence[Sequence[object]], technical: Mapping[str, str]
) -> tuple[int, dict[int, str]]:
    for at, row in enumerate(rows[:_HEADER_SEARCH]):
        columns: dict[int, str] = {}
        for i, cell in enumerate(row):
            label = clean(_text(cell)).rstrip(":* ")
            name = _FIELD.get(label) or technical.get(label)
            if name is None:
                continue
            if name in columns.values():
                raise CatalogFileError(f"hay dos columnas para el mismo dato: «{_text(cell)}»")
            columns[i] = name
        if {"sku", "description"} <= set(columns.values()):
            missing = [title for key, title in _REQUIRED.items() if key not in columns.values()]
            if missing:
                raise CatalogFileError(f"falta la columna {', '.join(missing)}")
            return at, columns
    raise CatalogFileError("no encuentro una fila de títulos con las columnas Código y Descripción")


def _product(row_no: int, cells: Mapping[str, object]) -> ProductRow:
    for key, title in _REQUIRED.items():
        if key not in cells:
            raise _RowError(f"falta {title}")
    uom = parse_uom(_text(cells["uom"]))
    if uom is None:
        raise _RowError(f"no reconozco la unidad «{_text(cells['uom'])}»")
    price = _scaled(cells.get("price"), 4, "el precio")
    if price == 0:
        raise _RowError("el precio es cero; déjalo vacío si no lo tienes")
    currency = None
    if price is not None:
        if "currency" not in cells:
            raise _RowError("tiene precio, pero falta la moneda")
        currency = _CURRENCIES.get(clean(_text(cells["currency"])))
        if currency is None:
            raise _RowError(f"no reconozco la moneda «{_text(cells['currency'])}»")
    return ProductRow(
        row_no=row_no,
        sku=_text(cells["sku"]),
        description=_text(cells["description"]),
        uom=uom,
        brand=_text(cells["brand"]) if "brand" in cells else None,
        price_e4=price,
        currency=currency,
        valid_to=_date(cells.get("valid_to")),
        stock_e3=_scaled(cells.get("stock"), 3, "el stock"),
        extra={k: _text(v) for k, v in cells.items() if k not in _HEADERS},
    )


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # Excel guarda el código 1001 como 1001.0
    return " ".join(str(value).split())


def _scaled(value: object, places: int, name: str) -> int | None:
    """Un número de Excel, o un texto sin separadores dudosos, como entero escalado."""
    if value is None or _text(value) == "":
        return None
    if isinstance(value, str) and not re.fullmatch(r"\d+(?:\.\d+)?", value.strip()):
        raise _RowError(f"no entiendo {name} «{_text(value)}»; escríbelo como número")
    try:
        # 15 cifras significativas son las que conserva Excel.
        number = Decimal(format(value, ".15g") if isinstance(value, float) else str(value).strip())
    except InvalidOperation as error:
        raise _RowError(f"no entiendo {name} «{_text(value)}»") from error
    scaled = number.scaleb(places)
    if number < 0:
        raise _RowError(f"{name} es negativo")
    if scaled != scaled.to_integral_value():
        raise _RowError(f"{name} {number} tiene más de {places} decimales; redondéalo en el Excel")
    return int(scaled)


def _date(value: object) -> date | None:
    if value is None or _text(value) == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(_text(value), pattern).date()  # noqa: DTZ007
        except ValueError:
            continue
    raise _RowError(f"no entiendo la fecha «{_text(value)}»; usa día/mes/año")


def template(attribute_names: Sequence[str]) -> bytes:
    """Libro vacío con los títulos. Los ejemplos están en otra hoja, para que no se carguen."""
    main = ["Código", "Descripción", "Unidad", "Precio", "Moneda", "Válido hasta", "Stock", "Marca"]
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True}) as book:
        bold = book.add_format({"bold": True, "bg_color": "#DCEBF1", "bottom": 1})
        light = book.add_format({"italic": True, "bg_color": "#F2F5F6", "bottom": 1})
        day = book.add_format({"num_format": "dd/mm/yyyy"})
        sheet = book.add_worksheet("Productos")
        sheet.write_row(0, 0, main, bold)
        sheet.write_row(0, len(main), attribute_names, light)
        sheet.set_column(0, 0, 18)
        sheet.set_column(1, 1, 58)
        sheet.set_column(2, len(main) + len(attribute_names), 15)
        sheet.set_column(5, 5, 15, day)
        sheet.freeze_panes(1, 2)
        notes = book.add_worksheet("Cómo llenarlo")
        notes.set_column(0, 0, 22)
        notes.set_column(1, 1, 95)
        for row, (title, text) in enumerate(_HELP):
            notes.write(row, 0, title, book.add_format({"bold": True, "valign": "top"}))
            notes.write(row, 1, text, book.add_format({"text_wrap": True}))
    return output.getvalue()


_HELP = (
    ("Qué llenar", "Solo la hoja Productos, una fila por producto. Esta hoja no se lee."),
    ("Obligatorio", "Código, Descripción y Unidad (und, m, kg…)."),
    (
        "Descripción",
        "El programa saca de aquí los datos técnicos. Escríbela completa, por ejemplo: "
        'Tubo 4" SCH 40 A106 Gr.B sin costura B36.10M',
    ),
    ("Precio y Moneda", "Sin IGV. Moneda: USD o PEN. Si no hay precio, se preguntará al cotizar."),
    ("Válido hasta", "Vacío: el precio no vence."),
    (
        "Columnas grises",
        "Opcionales. Sirven para indicar un dato que la descripción no dice, o que el programa no "
        "entendió. Lo que escribas aquí manda sobre la descripción.",
    ),
)
