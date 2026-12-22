"""Recorre el escenario S01 desde el correo del cliente hasta los documentos finales.

Uso: python -m pipequote.services.demo <carpeta de salida>

La respuesta del modelo se reproduce de `data/demo/recordings`, sin red ni clave; todo lo demás se
ejecuta de verdad. Las decisiones son simuladas: muestran el flujo, no un criterio técnico.
"""

import argparse
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pipequote.contracts.enums import Currency, DecisionType, Uom
from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.request_store import load_candidates, load_lines
from pipequote.infrastructure.db.seed import seed
from pipequote.infrastructure.llm import RecordedExtractor, load_settings
from pipequote.services.common import Actor, QuoteTerms
from pipequote.services.extraction import extract_request
from pipequote.services.intake import receive_email
from pipequote.services.quotes import Approval, approve_quote, export_quote, prepare_quote
from pipequote.services.review import (
    correct_quantity,
    record_decision,
    set_global_discount,
)

_DATA = Path(__file__).parents[3] / "data"
TERMS = QuoteTerms(issue_date=date(2026, 12, 18), currency=Currency.USD)
_START = datetime(2026, 12, 18, 14, 5, tzinfo=UTC)
_SALES, _TECHNICAL, _APPROVER = 1, 2, 3


def load_s01(connection: sqlite3.Connection, originals: Path) -> int:
    """Lee el correo y lo interpreta con la respuesta grabada. Devuelve su número."""
    receipt = receive_email(
        connection,
        (_DATA / "demo/cases/s01.eml").read_bytes(),
        originals,
        Actor(_SALES, _START),
        is_synthetic=True,
        customer_id=1,
    )
    extract_request(
        connection,
        receipt.request_id,
        RecordedExtractor(_DATA / "demo/recordings"),
        load_settings(),
        TERMS,
        at=_START,
    )
    return receipt.request_id


def decide_s01(connection: sqlite3.Connection, request_id: int) -> None:
    """Las decisiones de cada rol en S01, con un minuto entre una y otra."""

    def actor(user_id: int, minute: int) -> Actor:
        return Actor(user_id, _START + timedelta(minutes=minute))

    lines = {stored.line_no: stored.line.line_id for stored in load_lines(connection, request_id)}
    sku = "SELECT product_id FROM product WHERE sku = 'DEMO-PIPE-4-S40-A106B'"
    (pipe_product,) = connection.execute(sku).fetchone()
    pipe = next(
        row.candidate_id
        for row in load_candidates(connection, lines[3])
        if row.product_id == pipe_product
    )
    record_decision(
        connection,
        lines[3],
        DecisionType.ACCEPT_SUBSTITUTE,
        TERMS,
        actor(_TECHNICAL, 10),
        "Decisión simulada: no se contrastó con la norma dimensional.",
        candidate_id=pipe,
    )
    record_decision(
        connection,
        lines[3],
        DecisionType.SET_DISCOUNT,
        TERMS,
        actor(_SALES, 11),
        "Descuento por volumen.",
        discount_bp=500,
    )
    for minute, line_no, price_e4 in ((12, 4, 3_800_000), (14, 5, 2_500_000)):
        correct_quantity(
            connection,
            lines[line_no],
            1000,
            Uom.SERVICE,
            TERMS,
            actor(_SALES, minute),
            "Servicio cotizado como un global.",
        )
        record_decision(
            connection,
            lines[line_no],
            DecisionType.SET_PRICE,
            TERMS,
            actor(_SALES, minute + 1),
            "Precio ficticio para la demostración.",
            unit_price_e4=price_e4,
        )
    set_global_discount(
        connection, request_id, 200, TERMS, actor(_SALES, 16), "Descuento comercial."
    )
    record_decision(
        connection,
        lines[1],
        DecisionType.EXCLUDE,
        TERMS,
        actor(_APPROVER, 17),
        "Pendiente: material del trim",
    )


def quote_s01(connection: sqlite3.Connection, originals: Path) -> Approval:
    request_id = load_s01(connection, originals)
    decide_s01(connection, request_id)
    quote = prepare_quote(
        connection, request_id, TERMS, Actor(_SALES, _START + timedelta(minutes=18))
    )
    approver = Actor(_APPROVER, _START + timedelta(minutes=20))
    return approve_quote(connection, quote.quote_id, approver)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genera la cotización de demostración S01.")
    parser.add_argument("output", type=Path, help="carpeta de salida")
    directory = parser.parse_args(argv).output
    with closing(connect(":memory:")) as connection:
        migrate(connection)
        seed(connection, _DATA)
        approval = quote_s01(connection, directory / "originales")
        for path in export_quote(connection, approval.quote.quote_id, directory):
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
