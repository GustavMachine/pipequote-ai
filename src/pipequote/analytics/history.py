"""Actividad simulada de tres semanas, para que el informe tenga algo que mostrar.

Las solicitudes son ficticias, pero pasan por el programa de verdad: lectura, reglas, excepciones,
precios y aprobación. Lo simulado es cuándo llega cada una, qué pide y cuánto tarda cada persona en
decidir. Por eso los tiempos **no miden nada**: solo enseñan cómo se vería una oficina en marcha.

Todo sale de huellas, sin números aleatorios: el resultado es siempre el mismo.
"""

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import cast

from pipequote.contracts.enums import (
    AttributeCode,
    Currency,
    DecisionType,
    ExceptionCode,
    LlmMode,
    Uom,
    Verdict,
)
from pipequote.domain.exceptions import CATALOG
from pipequote.infrastructure.db import request_store, review_store
from pipequote.infrastructure.db.review_store import ExceptionRow
from pipequote.infrastructure.gold import read_blocks
from pipequote.infrastructure.llm import ExtractionInput, ModelReply, load_settings
from pipequote.infrastructure.llm.recordings import HANDWRITTEN
from pipequote.infrastructure.synthetic.catalog import Product, bucket, build_products, price_e4
from pipequote.infrastructure.synthetic.requests import (
    FAMILIES,
    Item,
    Scenario,
    build_answer,
    build_message,
    materials_list,
    write_value,
)
from pipequote.services.common import LIMA, Actor, QuoteTerms
from pipequote.services.extraction import extract_request
from pipequote.services.intake import receive_email
from pipequote.services.quotes import approve_quote, prepare_quote, reject_quote
from pipequote.services.review import (
    correct_attribute,
    correct_quantity,
    record_decision,
    set_global_discount,
)

FIRST_DAY, LAST_DAY = date(2026, 12, 1), date(2026, 12, 18)
_HOLIDAYS = {date(2026, 12, 8)}
_OPENS, _CLOSES = time(8), time(18)
_END = datetime.combine(LAST_DAY, _CLOSES, LIMA)
_SALES, _TECHNICAL, _APPROVER = 1, 2, 3
_CUSTOMERS = 5
_PRICE_CODES = {
    ExceptionCode.NO_PRICE,
    ExceptionCode.PRICE_EXPIRED,
    ExceptionCode.CURRENCY_MISMATCH,
}
_FITTING = ("type", "nps", "nps_2", "schedule", "ends", "dim_std")
_ALL_FAMILIES = FAMILIES | {
    "TEE": ("Tee", "ASTM:A234-WPB", "A234 WPB", _FITTING),
    "REDUCER": ("Reducción", "ASTM:A234-WPB", "A234 WPB", _FITTING),
}


class _OfficeClosedError(Exception):
    """Se acabó el periodo: lo que falta queda pendiente, como en una oficina real."""


# Pedidos ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Order:
    """Un pedido y los productos a los que corresponde, en el mismo orden que sus líneas."""

    number: int
    sent: datetime
    products: Sequence[Product]
    case: Scenario

    def chance(self, topic: str, size: int = 100) -> int:
        return bucket(f"pedido-{self.number}", topic, size)


class _Prepared:
    """Responde con la transcripción correcta del pedido. No es un modelo y así queda anotado."""

    mode = LlmMode.RECORDED

    def __init__(self, answer: Mapping[str, object], at: datetime) -> None:
        self._reply = ModelReply(
            HANDWRITTEN, json.dumps(answer, ensure_ascii=False), recorded_at=at
        )

    def extract(self, request: ExtractionInput, model: str) -> ModelReply:
        return self._reply


@cache
def _products() -> dict[str, list[Product]]:
    return {
        category: [
            product
            for product in build_products()
            if product.category == category and product.attributes["material"] == material
        ]
        for category, (_, material, _, _) in _ALL_FAMILIES.items()
    }


def _item(product: Product, topic: str) -> Item:
    """El producto como lo pide un cliente: a veces olvida un dato o escribe el espesor como STD."""
    name, _, material, codes = _ALL_FAMILIES[product.category]
    found = product.attributes
    parts = {code: write_value(code, found[code]) for code in codes if code in found}
    parts["material"] = material
    if product.category == "VALVE" and bucket(topic, "olvido") < 30:
        parts.pop("trim", None)
    if product.category == "FLANGE" and bucket(topic, "olvido") < 15:
        del parts["face"]
    if product.category == "PIPE" and found["schedule"] == "SCH:40" and bucket(topic, "std") < 60:
        parts["schedule"] = "STD"
    is_pipe = product.uom == "M"
    quantity = (bucket(topic, "cantidad", 12) + 1) * (6 if is_pipe else 1)
    return Item(product.category, name, parts, str(quantity), "m" if is_pipe else "und")


def _orders() -> Iterator[_Order]:
    number, day = 0, FIRST_DAY
    while day <= LAST_DAY:
        if day.weekday() < 5 and day not in _HOLIDAYS:
            for position in range(2 + bucket(day.isoformat(), "pedidos", 4)):
                number += 1
                topic = f"pedido-{number}"
                minutes = position * 110 + bucket(topic, "minuto", 60)
                sent = datetime.combine(day, _OPENS, LIMA) + timedelta(minutes=minutes)
                chosen: dict[str, tuple[Item, Product]] = {}
                for line in range(2 + bucket(topic, "lineas", 7)):
                    family = _pick(list(_products()), topic, f"familia-{line}")
                    product = _pick(_products()[family], topic, f"producto-{line}")
                    item = _item(product, f"{topic}-{product.sku}")
                    chosen[item.text] = item, product  # sin filas repetidas
                items, products = zip(*chosen.values(), strict=True)
                yield _Order(number, sent.astimezone(UTC), products, _scenario(number, items))
        day += timedelta(days=1)


def _pick[T](options: Sequence[T], topic: str, purpose: str) -> T:
    return options[bucket(topic, purpose, len(options))]


def _scenario(number: int, items: Sequence[Item]) -> Scenario:
    body = "Estimados: agradeceremos cotizar los materiales de la lista adjunta.\n"
    return Scenario(f"Pedido de materiales {number}", body, items, [materials_list(items)])


# Oficina ----------------------------------------------------------------------------------------


def _later(at: datetime, minutes: int) -> datetime:
    """Suma tiempo de trabajo: de lunes a viernes, de 8 a 18 h de Lima."""
    moment, left = at.astimezone(LIMA), timedelta(minutes=minutes)
    while True:
        day = moment.date()
        opens, closes = (datetime.combine(day, hour, LIMA) for hour in (_OPENS, _CLOSES))
        if day.weekday() < 5 and day not in _HOLIDAYS and moment < closes:
            moment = max(moment, opens)
            if moment + left <= closes:
                break
            left -= closes - moment
        moment = datetime.combine(day + timedelta(days=1), _OPENS, LIMA)
    moment += left
    if moment > _END:
        raise _OfficeClosedError
    return moment.astimezone(UTC)


@dataclass
class _Case:
    """Lleva un pedido hasta donde dé tiempo."""

    db: sqlite3.Connection
    order: _Order
    request_id: int
    at: datetime
    steps: int = 0

    def act(self, user_id: int, shortest: int, longest: int) -> Actor:
        """Alguien decide, tras un rato que sale de la huella del pedido."""
        self.steps += 1
        wait = shortest + self.order.chance(f"espera-{self.steps}", longest - shortest)
        self.at = _later(self.at, wait)
        return Actor(user_id, self.at)

    @property
    def terms(self) -> QuoteTerms:
        return QuoteTerms(self.at.astimezone(LIMA).date(), Currency.USD)

    def run(self) -> None:
        while issue := self._next_issue():
            self._solve(issue)
        if self.order.chance("descuento") < 35:
            percent = 100 * (1 + self.order.chance("porcentaje", 3))
            actor = self.act(_SALES, 5, 30)
            set_global_discount(
                self.db, self.request_id, percent, self.terms, actor, "Cliente frecuente"
            )
        quote_id = self._prepare()
        if self.order.chance("rechazo") < 15:
            actor = self.act(_APPROVER, 20, 300)
            reject_quote(self.db, quote_id, actor, "Revisar el descuento")
            actor = self.act(_SALES, 10, 90)
            set_global_discount(
                self.db, self.request_id, 100, self.terms, actor, "Ajuste pedido en la aprobación"
            )
            quote_id = self._prepare()
        approve_quote(self.db, quote_id, self.act(_APPROVER, 20, 400))
        if self.order.chance("cambio") < 12:
            line = self._line(0).line
            actor = self.act(_SALES, 200, 900)
            correct_quantity(
                self.db,
                line.line_id,
                (line.quantity_e3 or 0) * 2,
                line.uom or Uom.EA,
                self.terms,
                actor,
                "El cliente duplicó la cantidad",
            )
            while issue := self._next_issue():
                self._solve(issue)
            approve_quote(self.db, self._prepare(), self.act(_APPROVER, 20, 400))

    def _prepare(self) -> int:
        actor = self.act(_SALES, 5, 60)
        return prepare_quote(self.db, self.request_id, self.terms, actor).quote_id

    def _line(self, position: int) -> request_store.StoredLine:
        return request_store.load_lines(self.db, self.request_id)[position]

    def _next_issue(self) -> ExceptionRow | None:
        return next(
            (
                issue
                for issue in review_store.open_exceptions(self.db, self.request_id)
                if CATALOG[issue.code].is_blocking
            ),
            None,
        )

    def _solve(self, issue: ExceptionRow) -> None:
        line_id = issue.line_id
        if line_id is None:
            raise NotImplementedError(issue.code)
        lines = request_store.load_lines(self.db, self.request_id)
        position = next(i for i, stored in enumerate(lines) if stored.line.line_id == line_id)
        product = self.order.products[position]
        gives_up = self.order.chance(f"desiste-{position}") < 15
        if issue.code is ExceptionCode.MISSING_ATTRIBUTE and not gives_up:
            for name in cast(list[str], issue.detail["fields"]):
                code = AttributeCode(name)
                actor = self.act(_SALES, 60, 900)
                correct_attribute(
                    self.db,
                    line_id,
                    code,
                    write_value(code, product.attributes[code]),
                    self.terms,
                    actor,
                    "Confirmado por el cliente",
                )
        elif issue.code is ExceptionCode.TECHNICAL_REVIEW and not gives_up:
            self._decide(
                line_id,
                DecisionType.ACCEPT_SUBSTITUTE,
                self.act(_TECHNICAL, 60, 700),
                "Decisión simulada, sin contrastar con la norma",
                candidate_id=self._candidate(line_id, Verdict.REVIEW_REQUIRED),
            )
        elif issue.code is ExceptionCode.MULTIPLE_EXACT:
            self._decide(
                line_id,
                DecisionType.SELECT_PRODUCT,
                self.act(_SALES, 5, 60),
                "Marca habitual del cliente",
                candidate_id=self._candidate(line_id, Verdict.EXACT),
            )
        elif issue.code in _PRICE_CODES and not gives_up:
            self._decide(
                line_id,
                DecisionType.SET_PRICE,
                self.act(_SALES, 60, 800),
                "Precio ficticio para la simulación",
                unit_price_e4=price_e4(product),
            )
        else:
            self._decide(
                line_id,
                DecisionType.EXCLUDE,
                self.act(_APPROVER, 120, 900),
                "Sin respuesta a tiempo",
            )

    def _decide(
        self, line_id: int, kind: DecisionType, actor: Actor, reason: str, **values: int
    ) -> None:
        record_decision(self.db, line_id, kind, self.terms, actor, reason, **values)

    def _candidate(self, line_id: int, verdict: Verdict) -> int:
        candidates = request_store.load_candidates(self.db, line_id)
        return next(c.candidate_id for c in candidates if c.verdict == verdict)


def simulate(connection: sqlite3.Connection, originals: Path) -> None:
    """Llena una base recién creada con la actividad del periodo."""
    for order in _orders():
        case = order.case
        email = build_message(
            f"pedido-{order.number}",
            case.subject,
            case.body,
            case.attachments,
            case.sender,
            order.sent,
        )
        receipt = receive_email(
            connection,
            email,
            originals,
            Actor(_SALES, order.sent),
            is_synthetic=True,
            customer_id=1 + order.chance("cliente", _CUSTOMERS),
        )
        work = _Case(connection, order, receipt.request_id, order.sent)
        try:
            at = work.act(_SALES, 5, 60).at
            answer = build_answer(case, read_blocks("pedido.eml", email))
            extract_request(
                connection,
                receipt.request_id,
                _Prepared(answer, order.sent),
                load_settings(),
                work.terms,
                at=at,
            )
            work.run()
        except _OfficeClosedError:
            continue
