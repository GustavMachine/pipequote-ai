"""Textos de la interfaz: lo que viene de un documento se muestra, no se interpreta."""

import re
from enum import StrEnum

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    CheckResult,
    DecisionType,
    EquivalenceRelation,
    EquivalenceStatus,
    ExceptionCode,
    QuoteStatus,
    RequirementKind,
    Role,
    Verdict,
    Verification,
)
from pipequote.ui import text
from pipequote.ui.text import describe_issue, mark_quotes, plain, read_decimal, table


@pytest.mark.parametrize(
    "hostile",
    [
        "![foto](https://malo.example/x.png)",
        "[pulsa aquí](javascript:alert(1))",
        "<script>alert(1)</script>",
        "**Aprobada** :red[urgente] $x$ `codigo`",
    ],
)
def test_document_text_is_not_markup(hostile: str) -> None:
    shown = plain(hostile)
    assert not re.search(r"(?<!\\)[\[\]()<>*`$:!]", shown)


@pytest.mark.parametrize(
    "address",
    ["https://malo.example/pago", "HTTP://malo.example", "www.malo.example", "a@b.example"],
)
def test_addresses_do_not_become_links(address: str) -> None:
    """Los patrones son los que usa la biblioteca de Markdown sobre el texto ya interpretado."""
    visible = re.sub(r"\\(.)", r"\1", plain(address))
    assert visible.replace("\u2060", "") == address
    assert not re.search(r"(https?://|www(?=\.))[-.\w]+", visible, re.IGNORECASE)
    assert not re.search(r"[-.\w+]+@[-\w]+(\.[-\w]+)+", visible)


@given(st.text(max_size=80), st.lists(st.text(min_size=1, max_size=5), max_size=4))
def test_marked_text_only_adds_marks(source: str, quotes: list[str]) -> None:
    marked = mark_quotes(source, [*quotes, source[:3]], source[:3])
    assert re.sub(r'<mark class="pq-[12]">|</mark>', "", marked) == mark_quotes(source, [])
    assert "<script" not in marked.lower()


def test_chosen_quote_stands_out() -> None:
    shown = mark_quotes('Tubo 4" STD', ['4"', "STD"], "STD")
    assert shown == ('Tubo <mark class="pq-1">4&quot;</mark> <mark class="pq-2">STD</mark>')


def test_table_escapes_every_cell() -> None:
    shown = table(["<b>"], [["<img src=x onerror=alert(1)>"]], numeric=(0,))
    assert "<img" not in shown
    assert "<b>" not in shown


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("38.5", 3850),
        (" 0 ", 0),
        ("1200", 120_000),
        ("1,200", None),
        ("38,50", None),
        ("38.505", None),
        ("-1", None),
        ("1e3", None),
        ("", None),
        ("\u0663", None),
        ("1 200", None),
    ],
)
def test_amounts_are_read_without_guessing(written: str, expected: int | None) -> None:
    assert read_decimal(written, 2) == expected


@pytest.mark.parametrize(
    ("labels", "kind"),
    [
        (text.ROLES, Role),
        (text.QUOTE_STATUS, QuoteStatus),
        (text.VERIFICATION, Verification),
        (text.VERDICTS, Verdict),
        (text.CHECKS, CheckResult),
        (text.REQUIREMENTS, RequirementKind),
        (text.BILLINGS, Billing),
        (text.RELATIONS, EquivalenceRelation),
        (text.EQUIVALENCE_STATUS, EquivalenceStatus),
        (text.ACTIONS, DecisionType),
    ],
)
def test_every_code_has_a_label(labels: dict[str, str], kind: type[StrEnum]) -> None:
    assert set(kind) <= set(labels)


@pytest.mark.parametrize("code", list(ExceptionCode))
def test_every_issue_is_explained(code: ExceptionCode) -> None:
    names = {attribute: attribute.value for attribute in AttributeCode}
    detail: dict[str, JsonValue] = {
        "fields": ["trim"],
        "conflicts": [{"attribute_code": "nps", "values": [{"norm_value": "NPS:4"}]}],
    }
    shown = describe_issue(code, detail, names)
    assert shown
    assert code not in shown
