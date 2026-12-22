"""Comprobación de la respuesta del modelo: lo inventado se descarta y lo omitido avisa."""

from collections.abc import Mapping
from typing import Any

import pytest

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.enums import ExceptionCode
from pipequote.domain.extraction_check import check_extraction, is_quoted, quantity_cell

EMAIL, ROW, OTHER_ROW = "R1-D1-P1-B01", "R1-D2-S1-R02", "R1-D2-S1-R03"
BLOCKS = {
    EMAIL: "Las bridas con certificado 3.1. Incluir flete.",
    "R1-D2-S1-R01": "Descripción | Cant. | Und.",
    ROW: 'Descripción: Brida WN 4" CL150 A105 | Cant.: 60 | Und.: und',
    OTHER_ROW: 'Descripción: Tubo 1 1/2" SCH 40S TP316L | Cant.: 12 | Und.: m',
}


def cite(quote: str, block_id: str = ROW) -> dict[str, str]:
    return {"block_id": block_id, "quote": quote}


def item(ref: str = "I1", block_id: str = ROW, **changes: Any) -> dict[str, Any]:
    is_flange = block_id == ROW
    quantity = "60" if is_flange else "12"
    uom = "und" if is_flange else "m"
    return {
        "item_ref": ref,
        "category": "FLANGE" if is_flange else "PIPE",
        "description_raw": 'Brida WN 4" CL150 A105' if is_flange else 'Tubo 1 1/2" SCH 40S TP316L',
        "quantity_raw": {"value": quantity, "evidence": cite(f"Cant.: {quantity}", block_id)},
        "uom_raw": {"value": uom, "evidence": cite(f"Und.: {uom}", block_id)},
        "attributes": [],
    } | changes


def attribute(code: str, value: str, quote: str, block_id: str = ROW) -> dict[str, Any]:
    return {"code": code, "value_raw": value, "evidence": cite(quote, block_id)}


def requirement(value: str, quote: str, block_id: str = EMAIL, **scope: Any) -> dict[str, Any]:
    return {
        "requirement_ref": "Q1",
        "nature": "SERVICE",
        "kind": "TRANSPORT",
        "value_raw": value,
        "scope": {"type": "ALL", "categories": [], "item_refs": []} | scope,
        "evidence": cite(quote, block_id),
    }


def check(
    items: list[Any],
    requirements: list[Any] | None = None,
    blocks: Mapping[str, str] = BLOCKS,
    **extra: Any,
) -> Any:
    payload = {"items": items, "requirements": requirements or [], "unparsed_fragments": []}
    return check_extraction(ExtractionPayload.model_validate(payload | extra, strict=False), blocks)


def both(*attributes: dict[str, Any]) -> list[dict[str, Any]]:
    return [item(attributes=list(attributes)), item("I2", OTHER_ROW)]


def reasons(checked: Any) -> list[tuple[str | None, object, object]]:
    return [(i.item_ref, i.detail.get("field"), i.detail["reason"]) for i in checked.issues]


def test_faithful_extraction_is_accepted_whole() -> None:
    items = both(
        attribute("type", "WN", "Brida WN"),
        attribute("class", "cl150", "CL150"),
        attribute("nps", "4”", '4"'),
    )
    checked = check(items, [requirement("flete", "Incluir flete")])
    assert checked.is_clean
    assert len(checked.payload.items[0].attributes) == 3
    assert len(checked.payload.requirements) == 1


@pytest.mark.parametrize(
    ("code", "value", "quote", "block_id", "reason"),
    [
        ("trim", "trim 8", "trim 8", ROW, "la cita no está en el documento"),
        ("trim", "trim 8", "CL150 A105", ROW, "el valor no está completo en la cita"),
        ("class", "CL300", "CL150", ROW, "el valor no está completo en la cita"),
        ("type", "WN", "WN", "R1-D9-P1-B01", "el bloque citado no existe"),
        ("material", "A10", "A105", ROW, "el valor no está completo en la cita"),
        ("material", "TP316L", "TP316L", OTHER_ROW, "el dato está en la fila de otra partida"),
    ],
)
def test_unsupported_attribute_is_discarded(
    code: str, value: str, quote: str, block_id: str, reason: str
) -> None:
    checked = check(both(attribute(code, value, quote, block_id)))
    assert checked.payload.items[0].attributes == []
    assert reasons(checked) == [("I1", code, reason)]


@pytest.mark.parametrize(
    ("value", "text", "whole_word", "expected"),
    [
        ("6", "Cant.: 60", False, False),
        ("60", "Cant.: 160", False, False),
        ("1", "Cant.: 1.200", False, False),
        ('1/2"', 'Tubo 1 1/2" SCH 40', False, False),
        ('1/2"', 'Tubo 1-1/2" SCH 40', False, False),
        ('1/2"', 'Tubo SCH 40 1/2"', False, True),
        ("1", 'Tubo 1 1/2"', False, False),
        ("B16", "Brida B16.5", False, False),
        ("TP316", "Tubo TP316L", True, False),
        ("SCH 10", "Tubo SCH 10S", True, False),
        ("XS", "Tubo XXS", True, False),
        ("RF", "Brida 150#RF", False, True),
        ("WN", "Brida WNRF", False, True),
        ("CL150", "Válvula  cl150", False, True),
        ("6", "6und", False, True),
        (" ", "Brida", False, False),
    ],
)
def test_value_must_not_be_a_fragment(
    value: str, text: str, whole_word: bool, expected: bool
) -> None:
    assert is_quoted(value, text, text, whole_word=whole_word) is expected


def test_quote_cannot_hide_that_the_value_is_cut() -> None:
    assert not is_quoted('1/2"', '1/2"', 'Tubo 1 1/2" SCH 40')


@pytest.mark.parametrize(
    ("text", "cell"),
    [
        ("Item: 1 | Cantidad: 6 | Und.: und", "6"),
        ("Qty: 6 pcs | Description: Gate valve", "6 pcs"),
        ("A: 1 | B: Brida | C: 60 | D: und", "1 | 60"),
        ("A: 60 | B: Brida | C: piezas", "60"),
        ("A: Brida | B: 60", None),
        ("Descripción | Cant. | Und.", None),
        ("MATERIALES PARA AGUA", None),
        ("Necesitamos 12 bridas", None),
    ],
)
def test_quantity_cell(text: str, cell: str | None) -> None:
    assert quantity_cell(text) == cell


@pytest.mark.parametrize(
    ("quantity", "quote", "reason"),
    [
        ("150", "CL150", "la columna de cantidad dice «60»"),
        ("4", '4"', "la columna de cantidad dice «60»"),
        ("6", "Cant.: 6", "la cita no está en el documento"),
        ("und", "Und.: und", "la columna de cantidad dice «60»"),
    ],
)
def test_wrong_quantity_leaves_the_line_without_one(quantity: str, quote: str, reason: str) -> None:
    raw = {"value": quantity, "evidence": cite(quote)}
    checked = check([item(quantity_raw=raw), item("I2", OTHER_ROW)])
    assert checked.payload.items[0].quantity_raw is None
    assert reasons(checked) == [("I1", "quantity", reason)]


def test_two_items_cannot_share_the_quantity_of_a_row() -> None:
    checked = check([item(), item("I2"), item("I3", OTHER_ROW)])
    assert [i.quantity_raw is not None for i in checked.payload.items] == [True, False, True]
    assert reasons(checked) == [("I2", "quantity", "otra partida ya usa la cantidad de esa fila")]


def test_omitted_row_is_reported() -> None:
    [issue] = check([item()]).issues
    assert (issue.code, issue.item_ref) == (ExceptionCode.UNREFERENCED_ROW, None)
    assert issue.detail["block_id"] == OTHER_ROW


def test_merging_two_rows_into_one_item_does_not_hide_the_omission() -> None:
    merged = item(attributes=[attribute("material", "TP316L", "TP316L", OTHER_ROW)])
    codes = [issue.code for issue in check([merged]).issues]
    assert codes == [ExceptionCode.EVIDENCE_NOT_FOUND, ExceptionCode.UNREFERENCED_ROW]


def test_row_without_quantity_is_not_lost_either() -> None:
    blocks = {
        "R1-D1-S1-R02": 'Ítem: 1 | Descripción: Codo 90 LR 4"',
        "R1-D1-S1-R03": "LÍNEA DE AGUA",
        "R1-D1-S1-R04": "Ítem: 2 | Descripción: Brida | Cant.: 60",
        "R1-D2-P1-B01": "Plazo: 5 días | Lugar: Ilo",
    }
    payload = ExtractionPayload(items=[], requirements=[], unparsed_fragments=[])
    found = [issue.detail["block_id"] for issue in check_extraction(payload, blocks).issues]
    assert found == ["R1-D1-S1-R02", "R1-D1-S1-R04"]


def test_row_used_as_a_requirement_is_covered() -> None:
    service = requirement("Tubo", "Descripción: Tubo", OTHER_ROW)
    assert check([item()], [service]).is_clean


def test_invented_item_disappears_but_leaves_a_trace() -> None:
    ghost = item(
        "I3",
        quantity_raw={"value": "999", "evidence": cite("999 bridas")},
        uom_raw=None,
        attributes=[],
    )
    checked = check([item(), item("I2", OTHER_ROW), ghost])
    assert [i.item_ref for i in checked.payload.items] == ["I1", "I2"]
    assert reasons(checked) == [(None, "quantity", "la cita no está en el documento")]


def test_item_without_any_citation_is_rejected() -> None:
    ghost = item("I3", quantity_raw=None, uom_raw=None)
    checked = check([item(), item("I2", OTHER_ROW), ghost])
    assert len(checked.payload.items) == 2
    assert reasons(checked) == [(None, "item", "la partida no cita ningún dato")]


def test_requirement_scope_drops_rejected_items() -> None:
    ghost = item("I3", quantity_raw=None, uom_raw=None)
    partial = requirement("flete", "Incluir flete", type="ITEMS", item_refs=["I1", "I3"])
    checked = check([item(), item("I2", OTHER_ROW), ghost], [partial])
    assert checked.payload.requirements[0].scope.item_refs == ["I1"]

    orphan = requirement("flete", "Incluir flete", type="ITEMS", item_refs=["I3"])
    checked = check([item(), item("I2", OTHER_ROW), ghost], [orphan])
    assert checked.payload.requirements == []
    assert (None, "requirement", "ninguna de sus partidas tiene respaldo") in reasons(checked)


def test_invented_requirement_is_discarded() -> None:
    checked = check([item(), item("I2", OTHER_ROW)], [requirement("pintura", "con pintura")])
    assert checked.payload.requirements == []
    assert reasons(checked) == [(None, "requirement", "la cita no está en el documento")]


def test_paraphrased_description_is_replaced_by_the_document() -> None:
    checked = check([item(description_raw="Brida premium"), item("I2", OTHER_ROW)])
    assert checked.is_clean
    assert checked.payload.items[0].description_raw == BLOCKS[ROW]


def test_what_the_model_did_not_understand_reaches_a_person() -> None:
    checked = check(
        [item(), item("I2", OTHER_ROW)],
        unparsed_fragments=[cite("certificado 3.1", EMAIL), cite("inventado", EMAIL)],
    )
    assert [issue.detail["value"] for issue in checked.issues] == ["certificado 3.1"]
    assert len(checked.payload.unparsed_fragments) == 1


# Celdas unidas ----------------------------------------------------------------------------------

MERGED = {
    ROW: "Descripción: Brida WN | Material: A105 | Cant.: 60 | Und.: und",
    OTHER_ROW: "Descripción: Brida SO | Material: [unida con B2] | Cant.: 12 | Und.: m",
}


def test_merged_cell_gives_its_value_to_every_row_it_covers() -> None:
    shared = attribute("material", "A105", "Material: A105")
    checked = check([item(), item("I2", OTHER_ROW, attributes=[shared])], blocks=MERGED)
    assert checked.is_clean
    assert len(checked.payload.items[1].attributes) == 1


@pytest.mark.parametrize(
    "row",
    [
        "Descripción: Brida SO | Material: [unida con B9] | Cant.: 12 | Und.: m",
        "Descripción: Brida SO | Norma: [unida con B2] | Cant.: 12 | Und.: m",
        "Descripción: Brida SO | Material: | Cant.: 12 | Und.: m",
    ],
)
def test_only_the_merged_cell_itself_is_shared(row: str) -> None:
    shared = attribute("material", "A105", "Material: A105")
    blocks = MERGED | {OTHER_ROW: row}
    checked = check([item(), item("I2", OTHER_ROW, attributes=[shared])], blocks=blocks)
    assert reasons(checked) == [("I2", "material", "el dato está en la fila de otra partida")]


def test_merged_quantity_is_not_repeated() -> None:
    blocks = MERGED | {OTHER_ROW: "Descripción: Brida SO | Cant.: [unida con C2] | Und.: m"}
    quantity = {"value": "60", "evidence": cite("Cant.: 60")}
    checked = check([item(), item("I2", OTHER_ROW, quantity_raw=quantity)], blocks=blocks)
    assert checked.payload.items[1].quantity_raw is None


def test_copying_a_merged_cell_does_not_hide_a_forgotten_row() -> None:
    attributes = [
        attribute("type", "SO", "Brida SO", OTHER_ROW),
        attribute("material", "A105", "Material: A105"),
    ]
    second = item("I2", OTHER_ROW, quantity_raw=None, attributes=attributes)
    checked = check([second], blocks=MERGED)
    assert [(i.code, i.detail["block_id"]) for i in checked.issues] == [
        (ExceptionCode.UNREFERENCED_ROW, ROW)
    ]
