"""Catálogo propio: se lee de un Excel, se enseña lo que se entendió y, si convence, se carga.

Los datos técnicos salen de la descripción con las mismas reglas que leen los pedidos. Lo que la
descripción no dice no se supone: se avisa, porque ese producto no podrá proponerse como exacto.
"""

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from pipequote.contracts import ExtractionResult
from pipequote.contracts.enums import AttributeCode, Category, RequestStatus, Verification
from pipequote.domain.baseline import read_description
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.normalization import find_missing, normalize_request, user_attribute
from pipequote.domain.review import CAN_SET_AMOUNTS
from pipequote.infrastructure.catalog_file import (
    CatalogFileError,
    ProductRow,
    RowProblem,
    read_products,
    template,
)
from pipequote.infrastructure.db import request_store, review_store
from pipequote.infrastructure.db.connection import insert, transaction
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.db.queries import load_query
from pipequote.infrastructure.db.request_store import timestamp
from pipequote.services.common import LIMA, Actor, QuoteTerms, ServiceError, require_role
from pipequote.services.evaluation import refresh
from pipequote.services.review import recompare_lines

_BRAND = AttributeCode.BRAND


@dataclass(frozen=True)
class CatalogProduct:
    """`missing`: datos críticos que ni la descripción ni las columnas indican."""

    row: ProductRow
    category: Category
    attributes: Mapping[AttributeCode, str]
    missing: tuple[AttributeCode, ...]


@dataclass(frozen=True)
class CatalogReading:
    products: list[CatalogProduct]
    problems: list[RowProblem]


@dataclass(frozen=True)
class CatalogSummary:
    products: int
    without_price: int


def catalog_template(connection: sqlite3.Connection) -> bytes:
    return template(list(_technical_names(connection)))


def _technical_names(connection: sqlite3.Connection) -> dict[str, AttributeCode]:
    """Nombre en español de cada atributo. La marca tiene su propia columna."""
    rows = connection.execute("SELECT name_es, attribute_code FROM attribute_def ORDER BY rowid")
    names = {row["name_es"]: AttributeCode(row["attribute_code"]) for row in rows}
    return {name: code for name, code in names.items() if code is not _BRAND}


def read_catalog(connection: sqlite3.Connection, content: bytes) -> CatalogReading:
    """Interpreta el archivo sin guardar nada."""
    names = _technical_names(connection)
    try:
        rows, problems = read_products(content, list(names))
    except CatalogFileError as error:
        raise ServiceError(str(error)) from error
    knowledge = load_knowledge(connection)
    sizes = {row[0] for row in connection.execute("SELECT nps_value FROM size_designation")}
    products = []
    for row in rows:
        found = _understand(row, names, knowledge, sizes)
        if isinstance(found, str):
            problems.append(RowProblem(row.row_no, found))
        else:
            products.append(found)
    return CatalogReading(products, sorted(problems, key=lambda problem: problem.row_no))


def _understand(
    row: ProductRow, names: Mapping[str, AttributeCode], knowledge: Knowledge, sizes: set[str]
) -> CatalogProduct | str:
    """El producto o, si no se puede cargar, por qué."""
    item = read_description(row.description, knowledge)
    if item.category is None:
        return (
            f"«{row.description}»: no reconozco la familia. Se admiten válvulas, tuberías, bridas, "
            "codos, tees y reducciones"
        )
    extraction = ExtractionResult(
        request_id=1, items=[item], requirements=[], unparsed_fragments=[]
    )
    [line] = normalize_request(extraction, knowledge).lines
    attributes = {a.code: a for a in line.attributes if a.verification is Verification.VERIFIED}
    # En `4 x 2"` la pulgada del segundo vale para los dos: no hay nada que suponer.
    attributes |= {a.code: a for a in line.attributes if a.rule_id == "SIZE" and a.norm_value}
    for name, raw in row.extra.items():
        written = user_attribute(names[name], raw, knowledge)
        if written is None:
            return f"no reconozco «{raw}» en la columna {name}"
        attributes[written.code] = written
    values = {code: a.norm_value for code, a in attributes.items() if a.norm_value}
    main = values.get(AttributeCode.NPS)
    if main is None:
        return f'«{row.description}»: falta el diámetro en pulgadas, por ejemplo 4"'
    for code in (AttributeCode.NPS, AttributeCode.NPS_2):
        if code in values and values[code] not in sizes:
            return f"el diámetro {values[code].partition(':')[2]} está fuera del alcance (½ a 12)"
    missing = find_missing(item.category, attributes.values(), set(), knowledge)
    return CatalogProduct(row, item.category, values, tuple(missing))


def catalog_summary(connection: sqlite3.Connection) -> CatalogSummary:
    row = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE NOT EXISTS ("
        " SELECT 1 FROM price WHERE price.product_id = product.product_id))"
        " FROM product WHERE is_active = 1"
    ).fetchone()
    return CatalogSummary(*row)


def load_catalog(
    connection: sqlite3.Connection,
    reading: CatalogReading,
    terms: QuoteTerms,
    actor: Actor,
    source: str,
) -> None:
    """Sustituye el catálogo por el leído. Lo que no está en el archivo deja de ofrecerse.

    Las cotizaciones aprobadas no cambian. Las solicitudes abiertas se vuelven a comparar.
    """
    if not reading.products:
        raise ServiceError("el archivo no tiene ningún producto que se pueda cargar")
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        if connection.execute("SELECT 1 FROM product WHERE is_synthetic = 1 LIMIT 1").fetchone():
            raise ServiceError("esta base es la de demostración: sus productos son ficticios")
        before = _products(connection)
        connection.execute("UPDATE product SET is_active = 0")
        connection.execute("DELETE FROM price WHERE product_id IS NOT NULL")
        connection.execute("DELETE FROM stock")
        for product in reading.products:
            _save(connection, product, terms, actor, source)
        if rows := connection.execute(load_query("unknown_catalog_values")).fetchall():
            raise ServiceError(f"valores fuera del vocabulario: {[tuple(r) for r in rows[:3]]}")
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="catalog",
            entity_id=1,
            action="LOAD_CATALOG",
            after={"file": source, "products": len(reading.products)},
        )
        _update_requests(connection, before, _products(connection), terms, actor)


type _Products = dict[int, tuple[str, bool, tuple[tuple[str, str], ...]]]


def _products(connection: sqlite3.Connection) -> _Products:
    """Familia, vigencia y atributos de cada producto: lo que puede cambiar un dictamen."""
    attributes: dict[int, list[tuple[str, str]]] = {}
    for row in connection.execute("SELECT * FROM product_attribute ORDER BY attribute_code"):
        attributes.setdefault(row["product_id"], []).append((row["attribute_code"], row["value"]))
    return {
        row["product_id"]: (
            row["category_code"],
            bool(row["is_active"]),
            (*attributes.get(row["product_id"], ()), ("brand", row["brand"] or "")),
        )
        for row in connection.execute("SELECT * FROM product")
    }


def _save(
    connection: sqlite3.Connection,
    product: CatalogProduct,
    terms: QuoteTerms,
    actor: Actor,
    source: str,
) -> None:
    row = product.row
    found = connection.execute(
        "SELECT product_id FROM product WHERE sku = ?", (row.sku,)
    ).fetchone()
    if found:
        product_id = int(found["product_id"])
        connection.execute(
            "UPDATE product SET category_code = ?, description = ?, brand = ?, uom = ?,"
            " is_active = 1 WHERE product_id = ?",
            (product.category, row.description, row.brand, row.uom, product_id),
        )
        connection.execute("DELETE FROM product_attribute WHERE product_id = ?", (product_id,))
    else:
        product_id = insert(
            connection,
            "product",
            sku=row.sku,
            category_code=product.category,
            description=row.description,
            brand=row.brand,
            uom=row.uom,
            is_active=1,
            is_synthetic=0,
        )
    connection.executemany(
        "INSERT INTO product_attribute VALUES (?, ?, ?)",
        [(product_id, code, value) for code, value in product.attributes.items()],
    )
    if row.price_e4 is not None:
        # Un precio que llega vencido empieza el día en que vence: así se ve como vencido.
        start = min(terms.issue_date, row.valid_to or terms.issue_date)
        insert(
            connection,
            "price",
            product_id=product_id,
            currency=row.currency,
            unit_price_e4=row.price_e4,
            valid_from=start.isoformat(),
            valid_to=row.valid_to.isoformat() if row.valid_to else None,
            source_label=f"{source}, {actor.at.astimezone(LIMA):%d/%m/%Y}",
        )
    if row.stock_e3 is not None:
        insert(
            connection,
            "stock",
            product_id=product_id,
            warehouse="Catálogo",
            quantity_e3=row.stock_e3,
            as_of=timestamp(actor.at),
        )


def _update_requests(
    connection: sqlite3.Connection,
    before: _Products,
    after: _Products,
    terms: QuoteTerms,
    actor: Actor,
) -> None:
    """Vuelve a comparar solo lo que pudo cambiar: hacerlo anula las decisiones de la línea."""
    changed = {
        state[0]
        for number in before.keys() | after.keys()
        if before.get(number) != after.get(number)
        for state in (before.get(number), after.get(number))
        if state is not None
    }
    open_requests = [
        row["request_id"]
        for row in connection.execute(
            "SELECT request_id FROM request WHERE status IN (?, ?)",
            (RequestStatus.IN_REVIEW, RequestStatus.READY),
        )
    ]
    for request_id in open_requests:
        lines = [
            stored.line.line_id
            for stored in request_store.load_lines(connection, request_id)
            if stored.line.category_code in changed
        ]
        recompare_lines(connection, lines, terms, actor, "Catálogo actualizado")
        refresh(
            connection,
            request_id,
            load_knowledge(connection),
            terms,
            at=actor.at,
            user_id=actor.user_id,
            note="catálogo actualizado",
        )
