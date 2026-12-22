import json
import sqlite3
from pathlib import Path

from pipequote.infrastructure.synthetic.catalog import GAPS, PINNED, build_products, gap, main


def test_versioned_catalog_is_current(root: Path) -> None:
    assert main(["--check", "--dir", str(root / "data/synthetic")]) == 0


def test_size_is_within_plan() -> None:
    assert 300 <= len(build_products()) <= 500


def test_every_deliberate_gap_is_present() -> None:
    assert {gap(product) for product in build_products()} == {None, *GAPS}


def test_scenario_products_have_no_gaps() -> None:
    pinned = [product for product in build_products() if product.sku in PINNED]
    assert len(pinned) == len(PINNED)
    for product in pinned:
        assert gap(product) is None
        assert product.attributes["certificate"] == "EN10204:3.1"


def test_everything_is_marked_as_synthetic(catalog_db: sqlite3.Connection) -> None:
    for table in ("product", "service", "customer"):
        query = f"SELECT count(*) FROM {table} WHERE is_synthetic = 0"
        assert catalog_db.execute(query).fetchone()[0] == 0
    real = catalog_db.execute("SELECT sku FROM product WHERE sku NOT LIKE 'DEMO-%'").fetchall()
    assert real == []


def test_products_have_every_applicable_critical_attribute(
    catalog_db: sqlite3.Connection,
) -> None:
    """Un hueco crítico en el catálogo sería un error, no un caso de demostración."""
    rules: dict[str, list[tuple[str, str, dict[str, list[str]]]]] = {}
    for row in catalog_db.execute("SELECT * FROM category_attribute"):
        condition = json.loads(row["applies_when"] or "{}")
        rule = (row["attribute_code"], row["criticality"], condition)
        rules.setdefault(row["category_code"], []).append(rule)

    problems = []
    for product in build_products():
        for code, criticality, condition in rules[product.category]:
            applies = all(product.attributes[key] in values for key, values in condition.items())
            present = code in product.attributes
            if criticality == "CRITICAL" and present != applies:
                problems.append((product.sku, code))
    assert problems == []


def test_some_lines_have_two_identical_products() -> None:
    """Dos marcas con iguales atributos: el caso de MULTIPLE_EXACT."""
    products = {product.sku: product for product in build_products()}
    alternatives = [sku for sku in products if sku.endswith("-ALT")]
    assert len(alternatives) == 6
    for sku in alternatives:
        original = products[sku.removesuffix("-ALT")]
        assert products[sku].attributes == original.attributes
        assert products[sku].brand != original.brand
