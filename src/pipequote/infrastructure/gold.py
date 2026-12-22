"""Casos anotados: documentos de entrada y la respuesta correcta que escribió una persona."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipequote.contracts.documents import BlockLocation, DocumentBlock
from pipequote.contracts.enums import AttributeCode, Category, RequirementKind
from pipequote.domain.extraction_metrics import Expected, ExpectedItem, ExpectedRequirement
from pipequote.infrastructure.documents import ParsedFile, identify, read_email, read_file

GOLD = Path(__file__).parents[3] / "evaluation/gold"
_DOCUMENTS = (".eml", ".pdf", ".xlsx", ".csv", ".txt")


class GoldError(Exception):
    """Un caso está mal anotado. El mensaje dice cuál y por qué."""


@dataclass(frozen=True)
class GoldCase:
    case_id: str
    group: str
    blocks: list[DocumentBlock]
    expected: Expected


def load_cases(directory: Path) -> list[GoldCase]:
    """Cada caso es un `.json`. Si no trae `blocks`, se lee el documento del mismo nombre."""
    cases = []
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            blocks = _blocks(raw["blocks"]) if "blocks" in raw else _read(_sibling(path))
            cases.append(GoldCase(path.stem, raw.get("group", "general"), blocks, _expected(raw)))
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise GoldError(f"{path.name}: {type(error).__name__}: {error}") from error
    return cases


def _blocks(raw: list[dict[str, str]]) -> list[DocumentBlock]:
    # La posición no interviene en la evaluación: el modelo no la recibe.
    location = BlockLocation(page_no=1, sheet_name=None, row_no=None, bbox=None)
    return [
        DocumentBlock(
            block_id=f"R1-{block['id']}",
            document_id=int(block["id"].split("-")[0].removeprefix("D")),
            location=location,
            text=block["text"],
            transcribed_by=None,
        )
        for block in raw
    ]


def _sibling(path: Path) -> Path:
    found = [path.with_suffix(suffix) for suffix in _DOCUMENTS if path.with_suffix(suffix).exists()]
    if len(found) != 1:
        raise ValueError("debe haber un solo documento con el mismo nombre")
    return found[0]


def _read(source: Path) -> list[DocumentBlock]:
    return read_blocks(source.name, source.read_bytes())


def read_blocks(name: str, content: bytes) -> list[DocumentBlock]:
    """Lee un documento suelto, sin registrarlo como solicitud."""
    files: list[ParsedFile] = []
    if name.endswith(".eml"):
        email = read_email(content)
        files = [email.body, *(read_file(identify(n, data), data) for n, data in email.attachments)]
    else:
        files = [read_file(identify(name, content), content)]
    return _blocks(
        [
            {"id": f"D{number}-{block.ref}", "text": block.text}
            for number, file in enumerate(files, start=1)
            for block in file.blocks
        ]
    )


def _expected(raw: Mapping[str, Any]) -> Expected:
    count = len(raw["items"])
    requirements = []
    for item in raw["requirements"]:
        positions = range(1, count + 1) if item["items"] == "ALL" else item["items"]
        if not all(1 <= position <= count for position in positions):
            raise ValueError(f"un requisito apunta a una partida que no existe: {positions}")
        requirements.append(
            ExpectedRequirement(
                RequirementKind(item["kind"]), frozenset(position - 1 for position in positions)
            )
        )
    return Expected(tuple(_item(item) for item in raw["items"]), tuple(requirements))


def _item(raw: Mapping[str, Any]) -> ExpectedItem:
    return ExpectedItem(
        category=Category(raw["category"]) if raw["category"] else None,
        quantity=raw["quantity"],
        uom=raw["uom"],
        attributes={
            AttributeCode(code): tuple(value) if isinstance(value, list) else (value,)
            for code, value in raw["attributes"].items()
        },
    )
