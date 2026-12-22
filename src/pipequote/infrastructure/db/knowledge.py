"""Carga el conocimiento técnico desde la base."""

import json
import sqlite3

from pipequote.contracts.enums import (
    AttributeCode,
    Category,
    Criticality,
    EquivalenceRelation,
    EquivalenceStatus,
)
from pipequote.domain.knowledge import AttributeRule, Equivalence, Knowledge, SizeDesignation


def load_knowledge(connection: sqlite3.Connection) -> Knowledge:
    """Solo incluye equivalencias `APPROVED`: las demás no deben influir en ningún dictamen."""
    rules: dict[Category, list[AttributeRule]] = {category: [] for category in Category}
    for row in connection.execute("SELECT * FROM category_attribute"):
        condition = json.loads(row["applies_when"] or "{}")
        rule = AttributeRule(
            code=AttributeCode(row["attribute_code"]),
            criticality=Criticality(row["criticality"]),
            applies_when={AttributeCode(code): frozenset(v) for code, v in condition.items()},
        )
        rules[Category(row["category_code"])].append(rule)

    aliases = {
        (AttributeCode(row["attribute_code"]), row["alias"]): row["canonical_value"]
        for row in connection.execute("SELECT * FROM term_alias")
    }
    sizes = {
        row["dn_value"]: SizeDesignation(
            nps=row["nps_value"], is_approved=row["status"] == EquivalenceStatus.APPROVED
        )
        for row in connection.execute("SELECT * FROM size_designation WHERE status <> 'RETIRED'")
    }
    equivalences = tuple(
        Equivalence(
            equivalence_id=row["equivalence_id"],
            attribute_code=AttributeCode(row["attribute_code"]),
            requested=row["requested_value"],
            offered=row["offered_value"],
            relation=EquivalenceRelation(row["relation"]),
            conditions={
                key: frozenset(values)
                for key, values in json.loads(row["conditions_json"] or "{}").items()
            },
        )
        for row in connection.execute("SELECT * FROM norm_equivalence WHERE status = 'APPROVED'")
    )
    return Knowledge(
        aliases=aliases,
        sizes_by_dn=sizes,
        rules={category: tuple(items) for category, items in rules.items()},
        equivalences=equivalences,
    )
