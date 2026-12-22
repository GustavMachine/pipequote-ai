"""Lo que la aplicación necesita para funcionar, leído de `config/app.toml`."""

import os
import sqlite3
import tomllib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path

from pipequote.contracts.enums import Currency
from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.seed import seed, seed_own
from pipequote.infrastructure.llm import (
    Extractor,
    ModelUnavailableError,
    RecordedExtractor,
    load_settings,
)
from pipequote.infrastructure.llm.openai_client import OpenAiExtractor
from pipequote.services.common import LIMA, QuoteTerms
from pipequote.services.extraction import (
    ExtractionOutcome,
    ExtractionUnavailableError,
    extract_request,
    read_without_ai,
)

_ROOT = Path(__file__).parents[3]
_CASES = _ROOT / "data/demo/cases"
CONFIG_VARIABLE = "PIPEQUOTE_CONFIG"
"""Permite usar otro archivo de configuración, por ejemplo en las pruebas."""


class ReadingMode(StrEnum):
    """Quién interpreta las solicitudes: un modelo, en vivo o grabado, o reglas sin IA."""

    LIVE = "LIVE"
    RECORDED = "RECORDED"
    RULES = "RULES"


@dataclass(frozen=True)
class Workspace:
    """`own_data`: base de trabajo del usuario, sin catálogo, clientes ni casos ficticios."""

    mode: ReadingMode
    own_data: bool
    demo_date: date | None
    database: Path
    originals: Path
    currency: Currency
    validity_days: int

    def now(self) -> datetime:
        """Hora real, o la misma hora del día simulado."""
        moment = datetime.now(LIMA)
        if self.demo_date is not None:
            moment = datetime.combine(self.demo_date, moment.time(), LIMA)
        return moment.astimezone(UTC)

    def terms(self) -> QuoteTerms:
        today = self.now().astimezone(LIMA).date()
        return QuoteTerms(today, self.currency, self.validity_days)

    def prepare(self) -> None:
        """Crea la base, con o sin los datos ficticios, o aplica las migraciones pendientes."""
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.open() as connection:
            migrate(connection)
            (users,) = connection.execute("SELECT count(*) FROM app_user").fetchone()
            if not users:
                (seed_own if self.own_data else seed)(connection, _ROOT / "data")

    @contextmanager
    def open(self) -> Iterator[sqlite3.Connection]:
        with closing(connect(self.database)) as connection:
            yield connection

    def interpret(self, connection: sqlite3.Connection, request_id: int) -> ExtractionOutcome:
        if self.mode is ReadingMode.RULES:
            return read_without_ai(connection, request_id, self.terms(), at=self.now())
        settings = load_settings()
        extractor: Extractor = RecordedExtractor(_ROOT / "data/demo/recordings")
        if self.mode is ReadingMode.LIVE:
            try:
                extractor = OpenAiExtractor(settings)
            except ModelUnavailableError as error:
                raise ExtractionUnavailableError(str(error)) from error
        return extract_request(
            connection, request_id, extractor, settings, self.terms(), at=self.now()
        )


@dataclass(frozen=True)
class DemoCase:
    """Correo sintético incluido en el proyecto. `expected` es lo que debe ocurrir con él."""

    code: str
    title: str
    expected: str

    def read(self) -> bytes:
        return (_CASES / f"{self.code.lower()}.eml").read_bytes()


def demo_cases() -> list[DemoCase]:
    raw = tomllib.loads((_CASES / "cases.toml").read_text(encoding="utf-8"))
    return [DemoCase(code, **texts) for code, texts in raw.items()]


def load_workspace(path: Path | None = None) -> Workspace:
    chosen = path or Path(os.environ.get(CONFIG_VARIABLE) or _ROOT / "config/app.toml")
    raw = tomllib.loads(chosen.read_text(encoding="utf-8"))
    mode, demo_date = ReadingMode(raw["mode"]), raw.get("demo_date")
    own_data = raw.get("own_data", False)
    if demo_date is not None and (mode is ReadingMode.LIVE or own_data):
        # El límite de gasto y la vigencia de los precios reales necesitan la fecha verdadera.
        raise ValueError(f"{chosen.name}: con mode = LIVE u own_data hay que quitar demo_date")
    return Workspace(
        mode=mode,
        own_data=own_data,
        demo_date=demo_date,
        database=_ROOT / raw["storage"]["database"],
        originals=_ROOT / raw["storage"]["originals"],
        currency=Currency(raw["quote"]["currency"]),
        validity_days=raw["quote"]["validity_days"],
    )
