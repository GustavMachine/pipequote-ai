"""Datos de la empresa que cotiza. Los escribe el usuario y salen tal cual en el documento."""

import sqlite3

from pipequote.contracts.quoting import Issuer
from pipequote.domain.review import CAN_SET_AMOUNTS
from pipequote.infrastructure.db import quote_store, review_store
from pipequote.infrastructure.db.connection import transaction
from pipequote.services.common import Actor, ServiceError, require_role

_RUC_LENGTH = 11
_RUC_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
MAX_LENGTH = 200
"""Por campo, para que la cabecera no desplace la tabla del documento."""


def load_issuer(connection: sqlite3.Connection) -> Issuer | None:
    return quote_store.load_issuer(connection)


def save_issuer(
    connection: sqlite3.Connection,
    actor: Actor,
    *,
    name: str,
    tax_id: str = "",
    address: str = "",
    contact: str = "",
) -> None:
    """Vale para las cotizaciones que se preparen desde ahora. Las aprobadas no cambian."""
    name, address, contact = (" ".join(text.split()) for text in (name, address, contact))
    tax_id = "".join(tax_id.split())
    if not name:
        raise ServiceError("falta el nombre de la empresa")
    if any(len(text) > MAX_LENGTH for text in (name, address, contact)):
        raise ServiceError(f"cada dato admite hasta {MAX_LENGTH} caracteres")
    if tax_id and not is_valid_ruc(tax_id):
        raise ServiceError(f"el RUC {tax_id} no es válido: revisa sus {_RUC_LENGTH} cifras")
    issuer = Issuer(
        name=name, tax_id=tax_id or None, address=address or None, contact=contact or None
    )
    with transaction(connection):
        require_role(connection, actor, CAN_SET_AMOUNTS)
        before = quote_store.load_issuer(connection)
        quote_store.save_issuer(connection, issuer)
        review_store.add_audit_event(
            connection,
            at=actor.at,
            user_id=actor.user_id,
            entity="issuer",
            entity_id=1,
            action="SAVE_ISSUER",
            before=before.model_dump() if before else None,
            after=issuer.model_dump(),
        )


def is_valid_ruc(text: str) -> bool:
    """Once cifras, la última de control (módulo 11). No prueba que el RUC exista."""
    if len(text) != _RUC_LENGTH or not (text.isascii() and text.isdigit()):
        return False
    total = sum(int(digit) * weight for digit, weight in zip(text, _RUC_WEIGHTS, strict=False))
    return int(text[-1]) == (11 - total % 11) % 10
