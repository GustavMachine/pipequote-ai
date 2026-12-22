"""Lector sin IA: qué recoge, con qué escritura y qué avisa."""

import sqlite3

import pytest

from pipequote.contracts.enums import AttributeCode
from pipequote.domain.baseline import line_amount, read_description
from pipequote.domain.extraction_check import check_extraction
from pipequote.domain.knowledge import Knowledge
from pipequote.domain.rules_reader import read_with_rules
from pipequote.infrastructure.db.knowledge import load_knowledge


@pytest.fixture
def knowledge(catalog_db: sqlite3.Connection) -> Knowledge:
    return load_knowledge(catalog_db)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("10 válvulas bola 2", ("10", "válvulas")),
        ("10 tubos SCH 40", ("10", None)),
        ("12 und de brida WN", ("12", "und")),
        ("3) 12 und brida WN", ("12", "und")),
        ("Brida WN 4 pulg, 12 und", ("12", "und")),
        ("- Tubo SCH 40: 60 m", ("60", "m")),
        ("2 - Codo 90°", None),
        ("Tubo SCH 80 x 6 m", None),
        ("Tubo de 6 m", None),
        ("Entregar en 5 días", None),
    ],
)
def test_amount_of_a_line(line: str, expected: tuple[str, str | None] | None) -> None:
    assert line_amount(line) == expected


@pytest.mark.parametrize(
    ("text", "sizes"),
    [
        ("Codo NPS 1-1/2 SCH 40", ["nps 1-1/2"]),
        ("Codo NPS 3/4", ["nps 3/4"]),
        ('Tubo 1½"', ['1½"']),
        ('Reducción 4 x 2"', ["4", '2"']),
        ('Tee reductora 4" x 4" x 2"', ['4"', '2"']),
        ('Tee 4x2x4"', ["4", "2"]),
        ('Tee 4x3x2"', []),
        ("Tee 4 x 2", []),
        ('Tubo 4" SCH 40 x 6 m', ['4"']),
        ('Brida 4 x 2"', []),
    ],
)
def test_sizes_are_complete_or_absent(knowledge: Knowledge, text: str, sizes: list[str]) -> None:
    """Un diámetro leído a medias, como 1 en lugar de 1-1/2, sería peor que ninguno."""
    item = read_description(text, knowledge)
    wanted = (AttributeCode.NPS, AttributeCode.NPS_2)
    assert [a.value_raw for a in item.attributes if a.code in wanted] == sizes


def test_keeps_the_customer_spelling_and_flags_the_rest(knowledge: Knowledge) -> None:
    blocks = {
        "D1-P1-B1": (
            "Buenas tardes:\n"
            '10 Válvulas Compuerta 4" CL150\n'
            '2 - Codo 90° LR 4" SCH 40\n'
            "Además unos 8 codos y 20 espárragos.\n"
            "Incluir certificado EN 10204 3.1.\n"
            "Tel. 987 654 321, entrega en 5 días."
        ),
        "D2-S1-R02": 'Ítem: 1 | Descripción: Brida WN 4" CL150 | Cant.: 6 | Und.: UND',
    }
    read = read_with_rules(blocks, knowledge)
    assert [item.description_raw for item in read.items] == [
        '10 Válvulas Compuerta 4" CL150',
        'Brida WN 4" CL150',
    ]
    assert read.items[1].uom_raw is not None
    assert read.items[1].uom_raw.value == "UND"
    assert [fragment.quote for fragment in read.unparsed_fragments] == [
        '2 - Codo 90° LR 4" SCH 40',
        "Además unos 8 codos y 20 espárragos.",
    ]
    assert [requirement.value_raw for requirement in read.requirements] == ["EN 10204 3.1"]
    # Todo lo leído es literal: la comprobación general no descarta nada.
    checked = check_extraction(read, blocks)
    assert len(checked.payload.items) == 2
    assert len(checked.issues) == 2
