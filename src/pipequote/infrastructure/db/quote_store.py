"""Versiones de cotización y su recorrido hasta el documento del cliente."""

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from pipequote.contracts import PricedQuote
from pipequote.contracts.enums import (
    AttributeCode,
    CheckResult,
    Currency,
    PriceOrigin,
    QuoteLineStatus,
    QuoteStatus,
    Uom,
)
from pipequote.contracts.quoting import Issuer, PricedLine
from pipequote.domain.pricing import TaxRate, calculate_tax
from pipequote.infrastructure.db.connection import insert
from pipequote.infrastructure.db.queries import load_query
from pipequote.infrastructure.db.request_store import timestamp


@dataclass(frozen=True)
class StoredQuote:
    quote_id: int
    request_id: int
    status: QuoteStatus
    priced: PricedQuote


@dataclass(frozen=True)
class LineSource:
    """Decisión y candidato que sustentan una línea cotizada."""

    decision_id: int | None
    candidate_id: int | None


@dataclass(frozen=True)
class CheckRow:
    attribute_code: AttributeCode
    attribute_name: str
    requested: str | None
    offered: str | None
    result: CheckResult
    raw_value: str | None
    is_inferred: bool
    equivalence_id: int | None


def fingerprint(quote: PricedQuote) -> str:
    """Huella del contenido, independiente del orden de las claves."""
    content = quote.model_dump(mode="json")
    if content["issuer"] is None:
        # Las aprobadas antes de que existiera este dato conservan su huella.
        del content["issuer"]
    for line in content["lines"]:
        if line["customer_description"] is None:
            del line["customer_description"]
    text = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def load_tax_rates(connection: sqlite3.Connection) -> list[TaxRate]:
    return [
        TaxRate(
            tax_rate_id=row["tax_rate_id"],
            igv_bp=row["igv_bp"],
            ipm_bp=row["ipm_bp"],
            valid_from=date.fromisoformat(row["valid_from"]),
            valid_to=date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
        )
        for row in connection.execute("SELECT * FROM tax_rate")
    ]


def load_issuer(connection: sqlite3.Connection) -> Issuer | None:
    row = connection.execute("SELECT name, tax_id, address, contact FROM issuer").fetchone()
    return Issuer(**dict(row)) if row else None


def save_issuer(connection: sqlite3.Connection, issuer: Issuer) -> None:
    connection.execute("DELETE FROM issuer")
    insert(connection, "issuer", issuer_id=1, **issuer.model_dump())


def next_quote_number(connection: sqlite3.Connection, prefix: str) -> str:
    """Siguiente correlativo del prefijo, por ejemplo `DEMO-2026-0002`."""
    rows = connection.execute(
        "SELECT quote_number FROM quote WHERE substr(quote_number, 1, ?) = ?", (len(prefix), prefix)
    )
    used = [int(row["quote_number"][len(prefix) :]) for row in rows]
    return f"{prefix}{max(used, default=0) + 1:04d}"


def save_quote(
    connection: sqlite3.Connection,
    *,
    request_id: int,
    status: QuoteStatus,
    quote: PricedQuote,
    tax_rate_id: int,
    sources: Mapping[int, LineSource],
    replaces: int | None,
) -> int:
    """Guarda la versión. `replaces` es un borrador sin congelar que se vuelve a calcular."""
    if replaces is not None:
        connection.execute("DELETE FROM quote_line WHERE quote_id = ?", (replaces,))
        connection.execute("DELETE FROM quote WHERE quote_id = ?", (replaces,))
    quote_id = insert(
        connection,
        "quote",
        **({"quote_id": replaces} if replaces is not None else {}),
        quote_number=quote.quote_number,
        version=quote.quote_version,
        request_id=request_id,
        status=status,
        customer_name=quote.customer_name,
        issuer_json=quote.issuer.model_dump_json() if quote.issuer else None,
        currency=quote.currency,
        issue_date=quote.issue_date.isoformat(),
        valid_until=quote.valid_until.isoformat(),
        subtotal_minor=quote.subtotal_minor,
        global_discount_bp=quote.global_discount_bp,
        global_discount_minor=quote.global_discount_minor,
        taxable_minor=quote.taxable_minor,
        tax_rate_id=tax_rate_id,
        tax_minor=quote.tax.tax_minor,
        total_minor=quote.total_minor,
    )
    for line in quote.lines:
        source = sources[line.line_id]
        insert(
            connection,
            "quote_line",
            quote_id=quote_id,
            line_id=line.line_id,
            decision_id=source.decision_id,
            candidate_id=source.candidate_id,
            status=line.status,
            description=line.description,
            customer_description=line.customer_description,
            quantity_e3=line.quantity_e3,
            uom=line.uom,
            unit_price_e4=line.unit_price_e4,
            price_origin=line.price_origin,
            gross_minor=line.gross_minor,
            discount_bp=line.discount_bp,
            discount_minor=line.discount_minor,
            net_minor=line.net_minor,
            note=line.note,
        )
    return quote_id


def load_quote(connection: sqlite3.Connection, quote_id: int) -> StoredQuote | None:
    """Reconstruye la cotización desde sus filas. Si fue aprobada, comprueba la huella."""
    row = connection.execute(
        """
        SELECT q.*, t.igv_bp, t.ipm_bp, r.is_synthetic
        FROM quote AS q JOIN tax_rate AS t USING (tax_rate_id) JOIN request AS r USING (request_id)
        WHERE q.quote_id = ?
        """,
        (quote_id,),
    ).fetchone()
    if row is None:
        return None
    lines = connection.execute(
        """
        SELECT q.*, l.line_no FROM quote_line AS q JOIN request_line AS l USING (line_id)
        WHERE q.quote_id = ? ORDER BY l.line_no
        """,
        (quote_id,),
    )
    priced = PricedQuote(
        quote_number=row["quote_number"],
        quote_version=row["version"],
        issuer=Issuer.model_validate_json(row["issuer_json"]) if row["issuer_json"] else None,
        customer_name=row["customer_name"],
        currency=Currency(row["currency"]),
        issue_date=date.fromisoformat(row["issue_date"]),
        valid_until=date.fromisoformat(row["valid_until"]),
        lines=[_to_priced_line(line) for line in lines],
        subtotal_minor=row["subtotal_minor"],
        global_discount_bp=row["global_discount_bp"],
        global_discount_minor=row["global_discount_minor"],
        taxable_minor=row["taxable_minor"],
        tax=calculate_tax(row["taxable_minor"], row["igv_bp"], row["ipm_bp"]),
        total_minor=row["total_minor"],
        is_synthetic=bool(row["is_synthetic"]),
    )
    if row["payload_sha256"] is not None and row["payload_sha256"] != fingerprint(priced):
        raise ValueError(f"la cotización {priced.quote_number} no coincide con su huella aprobada")
    return StoredQuote(quote_id, row["request_id"], QuoteStatus(row["status"]), priced)


def _to_priced_line(row: sqlite3.Row) -> PricedLine:
    return PricedLine(
        line_id=row["line_id"],
        line_no=row["line_no"],
        status=QuoteLineStatus(row["status"]),
        description=row["description"],
        customer_description=row["customer_description"],
        quantity_e3=row["quantity_e3"],
        uom=Uom(row["uom"]) if row["uom"] else None,
        unit_price_e4=row["unit_price_e4"],
        price_origin=PriceOrigin(row["price_origin"]) if row["price_origin"] else None,
        gross_minor=row["gross_minor"],
        discount_bp=row["discount_bp"],
        discount_minor=row["discount_minor"],
        net_minor=row["net_minor"],
        note=row["note"],
    )


def latest_quote_id(connection: sqlite3.Connection, request_id: int) -> int | None:
    row = connection.execute(
        "SELECT quote_id FROM quote WHERE request_id = ? ORDER BY version DESC LIMIT 1",
        (request_id,),
    ).fetchone()
    return row["quote_id"] if row else None


def set_quote_status(connection: sqlite3.Connection, quote_id: int, status: QuoteStatus) -> None:
    connection.execute("UPDATE quote SET status = ? WHERE quote_id = ?", (status, quote_id))


def approve(
    connection: sqlite3.Connection, quote: StoredQuote, *, user_id: int, at: datetime
) -> None:
    """Congela la versión. La aprobada anterior, si existe, queda reemplazada."""
    connection.execute(
        "UPDATE quote SET status = 'SUPERSEDED' WHERE request_id = ? AND status = 'APPROVED'",
        (quote.request_id,),
    )
    connection.execute(
        """
        UPDATE quote
        SET status = 'APPROVED', approved_by = ?, approved_at = ?, payload_sha256 = ?
        WHERE quote_id = ?
        """,
        (user_id, timestamp(at), fingerprint(quote.priced), quote.quote_id),
    )


def load_checks(connection: sqlite3.Connection, candidate_id: int) -> list[CheckRow]:
    rows = connection.execute(
        """
        SELECT c.*, d.name_es, a.raw_value, a.verification
        FROM match_check AS c
        JOIN attribute_def AS d USING (attribute_code)
        JOIN match_candidate AS m USING (candidate_id)
        LEFT JOIN line_attribute AS a ON a.line_id = m.line_id
            AND a.attribute_code = c.attribute_code AND a.superseded_by IS NULL
        WHERE c.candidate_id = ? ORDER BY c.check_id
        """,
        (candidate_id,),
    )
    return [
        CheckRow(
            attribute_code=AttributeCode(row["attribute_code"]),
            attribute_name=row["name_es"],
            requested=row["requested_value"],
            offered=row["offered_value"],
            result=CheckResult(row["result"]),
            raw_value=row["raw_value"],
            is_inferred=row["verification"] == "INFERRED",
            equivalence_id=row["equivalence_id"],
        )
        for row in rows
    ]


def trace_quote(connection: sqlite3.Connection, quote_id: int) -> list[sqlite3.Row]:
    """De cada importe a la decisión, el dictamen y la página o fila de origen."""
    return connection.execute(load_query("quote_trace"), {"quote_id": quote_id}).fetchall()
