"""Piezas que comparten los casos de uso."""

import sqlite3
from collections.abc import Set
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from pipequote.contracts.enums import Currency, Role
from pipequote.infrastructure.db.review_store import user_role

# Perú no cambia de hora. Las fechas comerciales son las de Lima; las horas se guardan en UTC.
LIMA = timezone(timedelta(hours=-5), "America/Lima")


class ServiceError(Exception):
    """La operación no procede. El mensaje está redactado para mostrarse a la persona."""


class NotAllowedError(ServiceError):
    """El rol de la persona no permite la operación."""


@dataclass(frozen=True)
class Actor:
    """Quién actúa y cuándo. La hora se recibe para que todo sea reproducible."""

    user_id: int
    at: datetime


@dataclass(frozen=True)
class QuoteTerms:
    """La fecha de emisión decide qué precios y qué tasa de impuesto están vigentes."""

    issue_date: date
    currency: Currency
    validity_days: int = 10


def require_role(connection: sqlite3.Connection, actor: Actor, allowed: Set[Role]) -> Role:
    role = user_role(connection, actor.user_id)
    if role is None:
        raise NotAllowedError("la persona no está registrada")
    if role not in allowed:
        names = " o ".join(sorted(allowed))
        raise NotAllowedError(f"esta acción corresponde a {names}, no a {role}")
    return role


def require_text(text: str) -> str:
    if not text.strip():
        raise ServiceError("falta escribir el motivo")
    return text.strip()
