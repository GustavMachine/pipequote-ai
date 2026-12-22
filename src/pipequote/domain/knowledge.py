"""Conocimiento técnico que usan la normalización y la compatibilidad.

Son datos, no código: se cargan de la base y cualquier corrección queda registrada allí.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from pipequote.contracts.enums import AttributeCode, Category, Criticality, EquivalenceRelation


@dataclass(frozen=True)
class AttributeRule:
    """`applies_when` vacío: aplica siempre. Si no, deben cumplirse todas sus condiciones."""

    code: AttributeCode
    criticality: Criticality
    applies_when: Mapping[AttributeCode, frozenset[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class SizeDesignation:
    nps: str
    is_approved: bool


@dataclass(frozen=True)
class Equivalence:
    """Relación aprobada y dirigida: lo ofrecido frente a lo pedido, no al revés.

    Las claves de `conditions` son `category` o un atributo del producto ofrecido.
    """

    equivalence_id: int
    attribute_code: AttributeCode
    requested: str
    offered: str
    relation: EquivalenceRelation
    conditions: Mapping[str, frozenset[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Knowledge:
    """`equivalences` contiene solo las aprobadas: quien carga los datos descarta las demás."""

    aliases: Mapping[tuple[AttributeCode, str], str]
    sizes_by_dn: Mapping[str, SizeDesignation]
    rules: Mapping[Category, tuple[AttributeRule, ...]]
    equivalences: tuple[Equivalence, ...] = ()


def rule_applies(
    rule: AttributeRule,
    requested: Mapping[AttributeCode, str],
    offered: Mapping[AttributeCode, str] | None = None,
) -> bool:
    """Evalúa la condición con lo pedido y, si el cliente no lo indicó, con lo ofrecido.

    Sin ninguno de los dos no se afirma que aplique: el atributo condicionante ya es crítico y
    su ausencia se informa por separado.
    """
    fallback = offered or {}
    return all(
        requested.get(code, fallback.get(code)) in values
        for code, values in rule.applies_when.items()
    )
