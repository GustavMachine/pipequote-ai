"""Prepara lo que se envía al modelo: instrucciones, esquema y bloques sin datos de contacto."""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pydantic import JsonValue

from pipequote.contracts import ExtractionPayload
from pipequote.contracts.documents import DocumentBlock

PROMPT_VERSION = "v1"
_PROMPT = Path(__file__).parents[4] / f"prompts/extraction/{PROMPT_VERSION}.md"

# Solo lo inconfundible: borrar un número de más podría llevarse una cantidad o un código.
_CONTACTS = (
    ("CORREO", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("RUC", re.compile(r"(?<![\w.,])(?:10|15|17|20)\d{9}(?![\w.,]\w)(?!\d)|RUC-DEMO-\d+")),
    (
        "TELEFONO",
        re.compile(
            r"\+\d{1,3}[ -]?\d(?:[ -]?\d){6,11}(?!\d)"
            r"|(?i:(?<=tel )|(?<=tel: )|(?<=tel\. )|(?<=telf )|(?<=telf: )|(?<=telf\. )"
            r"|(?<=cel )|(?<=cel: )|(?<=cel\. )|(?<=celular )|(?<=celular: )|(?<=teléfono )"
            r"|(?<=teléfono: )|(?<=whatsapp )|(?<=whatsapp: ))\(?\d(?:[ ()-]{0,2}\d){5,11}(?!\d)"
        ),
    ),
)


@dataclass(frozen=True)
class ExtractionInput:
    """Entrada lista para enviar, con lo necesario para deshacer los reemplazos."""

    instructions: str
    content: str
    """Los bloques, como JSON: ningún texto del cliente puede cerrar el contenedor."""
    schema: Mapping[str, JsonValue]
    block_ids: Mapping[str, str]
    """De los identificadores cortos que ve el modelo a los reales."""
    contacts: Mapping[str, str]

    @property
    def content_hash(self) -> str:
        """Identifica los documentos. Localiza las grabaciones."""
        return _sha256(self.content)

    @property
    def full_hash(self) -> str:
        """Cambia también con las instrucciones y el esquema. Evita repetir llamadas."""
        return _sha256(self.instructions, json.dumps(self.schema, sort_keys=True), self.content)

    @property
    def size(self) -> int:
        return len(self.instructions) + len(json.dumps(self.schema)) + len(self.content)

    def parse(self, text: str) -> ExtractionPayload:
        """Valida la respuesta y repone identificadores y datos de contacto.

        Un bloque desconocido se deja como está: la comprobación posterior lo rechaza.
        """
        payload = json.loads(ExtractionPayload.model_validate_json(text).model_dump_json())
        return ExtractionPayload.model_validate_json(json.dumps(self._restore(payload)))

    def _restore(self, value: JsonValue) -> JsonValue:
        if isinstance(value, dict):
            return {
                key: self.block_ids.get(str(item), item)
                if key == "block_id"
                else self._restore(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._restore(item) for item in value]
        if isinstance(value, str):
            for mark, original in self.contacts.items():
                value = value.replace(mark, original)
        return value


def build_input(blocks: Sequence[DocumentBlock]) -> ExtractionInput:
    """Los documentos se renumeran desde 1: el mismo contenido da siempre la misma entrada."""
    documents = {block.document_id: None for block in blocks}
    numbers = {document_id: number for number, document_id in enumerate(documents, start=1)}
    contacts: dict[str, str] = {}
    block_ids: dict[str, str] = {}
    content: list[dict[str, str]] = []
    for block in blocks:
        _, _, local = block.block_id.split("-", 2)
        short_id = f"D{numbers[block.document_id]}-{local}"
        block_ids[short_id] = block.block_id
        content.append({"id": short_id, "text": _hide_contacts(block.text, contacts)})
    return ExtractionInput(
        instructions=_PROMPT.read_text(encoding="utf-8"),
        content=json.dumps({"blocks": content}, ensure_ascii=False, separators=(",", ":")),
        schema=extraction_schema(),
        block_ids=block_ids,
        contacts=contacts,
    )


def _hide_contacts(text: str, contacts: dict[str, str]) -> str:
    marks = {original: mark for mark, original in contacts.items()}

    for kind, pattern in _CONTACTS:
        for match in pattern.findall(text):
            if match not in marks:
                marks[match] = f"[{kind}_{len(contacts) + 1}]"
                contacts[marks[match]] = match
            text = text.replace(match, marks[match])
    return text


@cache
def extraction_schema() -> Mapping[str, JsonValue]:
    """Esquema del contrato sin títulos ni descripciones, que solo gastarían tokens."""
    schema = _strip(ExtractionPayload.model_json_schema())
    assert isinstance(schema, dict)  # noqa: S101 - para el comprobador de tipos
    return schema


def _strip(node: JsonValue) -> JsonValue:
    if isinstance(node, dict):
        return {
            key: {name: _strip(item) for name, item in value.items()}
            if key in {"properties", "$defs"} and isinstance(value, dict)
            else _strip(value)
            for key, value in node.items()
            if key not in {"title", "description"}
        }
    return [_strip(item) for item in node] if isinstance(node, list) else node


def _sha256(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()
