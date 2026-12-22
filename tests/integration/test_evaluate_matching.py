"""La medición del motor: sale bien con el motor de verdad y mal con uno estropeado."""

import sqlite3
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

from pipequote.contracts.enums import AttributeCode, CheckResult
from pipequote.domain.compatibility import engine
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.services.evaluate_matching import MatchScore, measure, render_matching


@pytest.fixture
def small_catalog(catalog_db: sqlite3.Connection) -> sqlite3.Connection:
    """Una parte de cada familia: la medición completa se ejecuta como comando."""
    catalog_db.execute("UPDATE product SET is_active = 0 WHERE product_id % 8 <> 0")
    return catalog_db


def scores(connection: sqlite3.Connection) -> Mapping[str, MatchScore]:
    return measure(connection, load_knowledge(connection))


def test_rules_give_no_false_exact(small_catalog: sqlite3.Connection) -> None:
    found = scores(small_catalog)
    assert set(found) == {"igual", "cambiado", "incompleto"}
    for score in found.values():
        assert score.requests > 40
        assert (score.false_exact, score.missed_exact) == (0, 0)
    assert found["igual"].with_exact == found["igual"].requests
    assert found["igual"].not_found == 0
    report = render_matching(found, found["igual"].requests, datetime(2026, 12, 19, tzinfo=UTC))
    assert "no que sean técnicamente correctas" in report
    assert f"0/{found['cambiado'].requests} (0.00%–" in report


def test_a_broken_engine_is_noticed(
    small_catalog: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la medición no detectara esto, su cero no significaría nada."""
    original = engine._compare

    def careless(code: AttributeCode, requested: Any, offered: Any, *rest: Any) -> Any:
        if code is AttributeCode.CLASS and requested and offered:
            return CheckResult.MATCH, None
        return original(code, requested, offered, *rest)

    monkeypatch.setattr(engine, "_compare", careless)
    assert scores(small_catalog)["cambiado"].false_exact > 0
