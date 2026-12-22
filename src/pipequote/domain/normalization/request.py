"""Convierte la extracción literal en líneas con valores canónicos y su procedencia (M04)."""

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass

from pipequote.contracts import ExtractionResult, NormalizedRequest
from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    Criticality,
    LineType,
    RequirementKind,
    RequirementNature,
    ScopeType,
    SourceType,
    Verification,
)
from pipequote.contracts.extraction import ExtractedItem, ExtractedRequirement
from pipequote.contracts.matching import (
    AttributeConflict,
    ConflictingValue,
    MissingAttribute,
    NormalizedAttribute,
    NormalizedLine,
    NormalizedRequirement,
)
from pipequote.domain.knowledge import Knowledge, rule_applies
from pipequote.domain.normalization.values import (
    clean,
    counted_uom,
    parse_dn,
    parse_nps,
    parse_quantity_e3,
)

RULESET_VERSION = "norm-1.0"

_SIZES = (AttributeCode.NPS, AttributeCode.NPS_2)
_CONSTRAINT_ATTRIBUTES: Mapping[RequirementKind, tuple[AttributeCode, ...]] = {
    RequirementKind.CERTIFICATE: (AttributeCode.CERTIFICATE,),
    RequirementKind.STANDARD: (AttributeCode.DIM_STD, AttributeCode.DESIGN_STD),
}


@dataclass(frozen=True)
class _Mention:
    """Una aparición del atributo en los documentos."""

    raw: str
    block_id: str
    quote: str


@dataclass(frozen=True)
class _Reading:
    value: str | None
    verification: Verification
    rule_id: str | None


_UNREADABLE = _Reading(None, Verification.PENDING, None)


def normalize_request(extraction: ExtractionResult, knowledge: Knowledge) -> NormalizedRequest:
    """Numera las líneas desde 1: primero los productos y después los servicios."""
    lines: list[NormalizedLine] = []
    missing: list[MissingAttribute] = []
    conflicts: list[AttributeConflict] = []
    line_ids = {item.item_ref: number for number, item in enumerate(extraction.items, start=1)}
    targets = [_constraint_attribute(item, knowledge) for item in extraction.requirements]
    constraints = list(zip(extraction.requirements, targets, strict=True))

    for item in extraction.items:
        line_id = line_ids[item.item_ref]
        mentions = _collect_mentions(item, constraints)
        attributes, line_conflicts = _normalize_attributes(line_id, item, mentions, knowledge)
        conflicts += line_conflicts
        in_conflict = {conflict.attribute_code for conflict in line_conflicts}
        missing += [
            MissingAttribute(line_id=line_id, attribute_code=code, criticality=Criticality.CRITICAL)
            for code in find_missing(item.category, attributes, in_conflict, knowledge)
        ]
        quantity = item.quantity_raw.value if item.quantity_raw else None
        uom = item.uom_raw.value if item.uom_raw else None
        lines.append(
            NormalizedLine(
                line_id=line_id,
                source_ref=item.item_ref,
                line_type=LineType.PRODUCT,
                category_code=item.category,
                description_raw=item.description_raw,
                quantity_raw=quantity,
                quantity_e3=parse_quantity_e3(quantity) if quantity else None,
                uom_raw=uom,
                uom=counted_uom(uom) if uom else None,
                attributes=attributes,
            )
        )

    for requirement in extraction.requirements:
        if requirement.nature is RequirementNature.SERVICE:
            lines.append(_service_line(len(lines) + 1, requirement))

    return NormalizedRequest(
        request_id=extraction.request_id,
        ruleset_version=RULESET_VERSION,
        lines=lines,
        missing=missing,
        conflicts=conflicts,
        requirements=[
            NormalizedRequirement(
                requirement_ref=requirement.requirement_ref,
                nature=requirement.nature,
                kind=requirement.kind,
                value_raw=requirement.value_raw,
                block_id=requirement.evidence.block_id,
                line_ids=[
                    line_ids[item.item_ref]
                    for item in extraction.items
                    if _in_scope(requirement, item)
                ],
                attribute_code=target,
            )
            for requirement, target in constraints
        ],
    )


def _service_line(line_id: int, requirement: ExtractedRequirement) -> NormalizedLine:
    """La cantidad y el precio de un servicio los define una persona."""
    return NormalizedLine(
        line_id=line_id,
        source_ref=requirement.requirement_ref,
        line_type=LineType.SERVICE,
        category_code=None,
        description_raw=requirement.value_raw,
        quantity_raw=None,
        quantity_e3=None,
        uom_raw=None,
        uom=None,
        attributes=[],
    )


# Requisitos que condicionan atributos -----------------------------------------------------------


def _in_scope(requirement: ExtractedRequirement, item: ExtractedItem) -> bool:
    scope = requirement.scope
    if scope.type is ScopeType.ALL:
        return True
    if scope.type is ScopeType.CATEGORY:
        return item.category in scope.categories
    return item.item_ref in scope.item_refs


def _constraint_attribute(
    requirement: ExtractedRequirement, knowledge: Knowledge
) -> AttributeCode | None:
    """Atributo que representa una restricción; `None` si ninguno la entiende."""
    if requirement.nature is not RequirementNature.CONSTRAINT:
        return None
    value = clean(requirement.value_raw)
    for code in _CONSTRAINT_ATTRIBUTES.get(requirement.kind, ()):
        if (code, value) in knowledge.aliases:
            return code
    return None


def _collect_mentions(
    item: ExtractedItem, constraints: list[tuple[ExtractedRequirement, AttributeCode | None]]
) -> dict[AttributeCode, list[_Mention]]:
    """Reúne lo escrito en la partida y lo que le exigen los requisitos generales."""
    mentions: dict[AttributeCode, list[_Mention]] = {}
    for attribute in item.attributes:
        mention = _Mention(
            attribute.value_raw, attribute.evidence.block_id, attribute.evidence.quote
        )
        mentions.setdefault(attribute.code, []).append(mention)
    for requirement, code in constraints:
        if code is not None and _in_scope(requirement, item):
            source = requirement.evidence
            mention = _Mention(requirement.value_raw, source.block_id, source.quote)
            mentions.setdefault(code, []).append(mention)
    return mentions


# Atributos de una línea -------------------------------------------------------------------------


def _normalize_attributes(
    line_id: int,
    item: ExtractedItem,
    mentions: Mapping[AttributeCode, list[_Mention]],
    knowledge: Knowledge,
) -> tuple[list[NormalizedAttribute], list[AttributeConflict]]:
    attributes: dict[AttributeCode, NormalizedAttribute] = {}
    conflicts: list[AttributeConflict] = []

    # Los diámetros van al final: interpretar un DN depende de la norma dimensional de la línea.
    for code in sorted(mentions, key=lambda code: code in _SIZES):
        if code in _SIZES:
            standard = attributes.get(AttributeCode.DIM_STD)
            readings = [_read_size(item.raw, standard, knowledge) for item in mentions[code]]
        else:
            readings = [_read_term(code, item.raw, knowledge) for item in mentions[code]]
        attributes[code], conflict = _merge(line_id, code, mentions[code], readings)
        if conflict is not None:
            conflicts.append(conflict)

    _add_entailed(item.category, attributes)
    return [attributes[code] for code in AttributeCode if code in attributes], conflicts


def _read_term(code: AttributeCode, raw: str, knowledge: Knowledge) -> _Reading:
    if code is AttributeCode.BRAND:
        return _Reading(" ".join(raw.split()), Verification.VERIFIED, "TEXT")
    value = knowledge.aliases.get((code, clean(raw)))
    return _Reading(value, Verification.VERIFIED, "ALIAS") if value else _UNREADABLE


def _read_size(raw: str, standard: NormalizedAttribute | None, knowledge: Knowledge) -> _Reading:
    if size := parse_nps(raw):
        value, has_unit = size
        verification = Verification.VERIFIED if has_unit else Verification.INFERRED
        return _Reading(value, verification, "SIZE")
    if (dn := parse_dn(raw)) is None:
        return _UNREADABLE

    # Un DN solo se convierte si la línea es ASME o no indica norma (docs/05, §5).
    is_asme = standard is not None and (standard.norm_value or "").startswith("ASME:")
    designation = knowledge.sizes_by_dn.get(dn)
    if designation is None or (standard is not None and not is_asme):
        return _Reading(dn, Verification.VERIFIED, "SIZE")
    is_verified = is_asme and designation.is_approved
    verification = Verification.VERIFIED if is_verified else Verification.INFERRED
    return _Reading(designation.nps, verification, "DN-NPS")


def _merge(
    line_id: int, code: AttributeCode, mentions: list[_Mention], readings: list[_Reading]
) -> tuple[NormalizedAttribute, AttributeConflict | None]:
    """Une las apariciones de un atributo. Si discrepan o alguna no se entiende, queda pendiente."""
    values = {reading.value for reading in readings}
    conflict = None
    if len(values - {None}) > 1:
        conflict = AttributeConflict(
            line_id=line_id,
            attribute_code=code,
            values=[
                ConflictingValue(norm_value=reading.value, block_id=mention.block_id)
                for mention, reading in zip(mentions, readings, strict=True)
                if reading.value is not None
            ],
        )

    # Se muestra la aparición menos segura: ilegible, inferida o, si no hay, la primera.
    order = [Verification.PENDING, Verification.INFERRED, Verification.VERIFIED]
    position = min(range(len(readings)), key=lambda i: order.index(readings[i].verification))
    chosen = readings[position] if conflict is None else _UNREADABLE
    attribute = NormalizedAttribute(
        code=code,
        raw_value=mentions[position].raw,
        norm_value=chosen.value,
        source_type=SourceType.CUSTOMER_DOC,
        verification=chosen.verification,
        rule_id=chosen.rule_id,
        block_id=mentions[position].block_id,
        quote=mentions[position].quote,
    )
    return attribute, conflict


def _add_entailed(
    category: Category | None, attributes: dict[AttributeCode, NormalizedAttribute]
) -> None:
    """Completa datos que el cliente expresó de otra forma. Lista cerrada en docs/05, §5."""

    def known(code: AttributeCode) -> NormalizedAttribute | None:
        attribute = attributes.get(code)
        return attribute if attribute is not None and attribute.norm_value is not None else None

    def entail(
        code: AttributeCode,
        norm_value: str | None,
        source: NormalizedAttribute,
        rule_id: str,
        verification: Verification,
    ) -> None:
        # Solo si el cliente no lo mencionó: nunca corrige lo que escribió.
        if code not in attributes:
            attributes[code] = NormalizedAttribute(
                code=code,
                raw_value=source.raw_value,
                norm_value=norm_value,
                source_type=SourceType.RULE,
                verification=verification,
                rule_id=rule_id,
                block_id=source.block_id,
                quote=source.quote,
            )

    kind, nps = known(AttributeCode.TYPE), known(AttributeCode.NPS)
    if category is Category.TEE and kind and kind.norm_value == "EQUAL" and nps:
        entail(AttributeCode.NPS_2, nps.norm_value, nps, "EQUAL-TEE", nps.verification)

    face = known(AttributeCode.FACE)
    if category is Category.VALVE and face:
        entail(AttributeCode.ENDS, "FLG", face, "FACE-FLANGED", Verification.VERIFIED)

    # Depende del alcance de una norma sin contrastar, así que no se da por verificado.
    standard = known(AttributeCode.DIM_STD)
    if standard and standard.norm_value == "ASME:B16.9":
        entail(AttributeCode.ENDS, "BW", standard, "B16.9-BW", Verification.INFERRED)


def find_missing(
    category: Category | None,
    attributes: Iterable[NormalizedAttribute],
    in_conflict: Set[AttributeCode],
    knowledge: Knowledge,
) -> list[AttributeCode]:
    """Atributos críticos que el cliente no indicó o que no se pudieron interpretar."""
    if category is None:
        return []
    known = {item.code: item.norm_value for item in attributes if item.norm_value is not None}
    return [
        rule.code
        for rule in knowledge.rules[category]
        if rule.criticality is Criticality.CRITICAL
        and rule.code not in known
        and rule.code not in in_conflict
        and rule_applies(rule, known)
    ]


# Correcciones -----------------------------------------------------------------------------------


def read_user_value(code: AttributeCode, raw: str, knowledge: Knowledge) -> str | None:
    """Valor canónico de lo que escribe una persona, o `None` si no se reconoce.

    Un DN se conserva como DN: escribirlo no equivale a firmar su conversión a NPS.
    """
    text = " ".join(raw.split())
    if code in _SIZES:
        if text.startswith(("NPS:", "DN:")):
            text = text.replace(":", " ", 1)
        size = parse_nps(text)
        return size[0] if size else parse_dn(text)
    if code is AttributeCode.BRAND:
        return text or None
    if any(key == code and value == text for (key, _), value in knowledge.aliases.items()):
        return text
    return knowledge.aliases.get((code, clean(text)))


def user_attribute(
    code: AttributeCode, raw: str, knowledge: Knowledge
) -> NormalizedAttribute | None:
    """Atributo confirmado por una persona, o `None` si el valor no se reconoce."""
    norm_value = read_user_value(code, raw, knowledge)
    if norm_value is None:
        return None
    return NormalizedAttribute(
        code=code,
        raw_value=raw,
        norm_value=norm_value,
        source_type=SourceType.USER,
        verification=Verification.VERIFIED,
        rule_id=None,
        block_id=None,
        quote=None,
    )


def reinterpret(
    category: Category | None, attributes: Iterable[NormalizedAttribute], knowledge: Knowledge
) -> list[NormalizedAttribute]:
    """Rehace lo que depende de otros atributos: las deducciones y la lectura de los DN."""
    current = {item.code: item for item in attributes if item.source_type is not SourceType.RULE}
    standard = current.get(AttributeCode.DIM_STD)
    for code in _SIZES:
        size = current.get(code)
        # Un valor pendiente no se relee: puede venir de dos fuentes que se contradicen.
        if size is None or size.source_type is SourceType.USER or size.norm_value is None:
            continue
        reading = _read_size(size.raw_value or "", standard, knowledge)
        current[code] = NormalizedAttribute(
            code=code,
            raw_value=size.raw_value,
            norm_value=reading.value,
            source_type=size.source_type,
            verification=reading.verification,
            rule_id=reading.rule_id,
            block_id=size.block_id,
            quote=size.quote,
        )
    _add_entailed(category, current)
    return [current[code] for code in AttributeCode if code in current]
