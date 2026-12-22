"""Regla de dependencias de docs/02: ui → services → (domain, infrastructure)."""

import ast
import sys
from pathlib import Path

import pytest

# Módulos auxiliares sin reglas de negocio, disponibles para cualquier capa.
SHARED = {"generated_files"}
# Capas internas que puede importar cada una.
ALLOWED_LAYERS = {
    "contracts": set(),
    "domain": {"contracts"},
    "infrastructure": {"contracts", "domain"},
    "services": {"contracts", "domain", "infrastructure"},
    "analytics": {"contracts", "domain", "infrastructure", "services"},
    "ui": {"contracts", "domain", "services"},
}
# Capas con bibliotecas externas limitadas.
ALLOWED_EXTERNAL = {"contracts": {"pydantic"}, "domain": set()}


def violations(layer: str, source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("importación relativa")
                continue
            modules = [node.module or ""]
            if node.module == "pipequote":
                modules = [f"pipequote.{alias.name}" for alias in node.names]
        else:
            continue
        for module in modules:
            top, _, rest = module.partition(".")
            if top == "pipequote":
                target = rest.split(".")[0]
                if target != layer and target not in ALLOWED_LAYERS[layer] | SHARED:
                    found.append(module)
            elif (
                layer in ALLOWED_EXTERNAL
                and top not in (sys.stdlib_module_names | ALLOWED_EXTERNAL[layer])
            ) or (layer == "domain" and top == "sqlite3"):
                found.append(module)
    return found


def test_layers_respect_dependency_rule(root: Path) -> None:
    package = root / "src/pipequote"
    broken = {}
    for path in package.rglob("*.py"):
        parts = path.relative_to(package).parts
        if len(parts) == 1:
            continue
        assert parts[0] in ALLOWED_LAYERS, f"capa sin regla de dependencias: {parts[0]}"
        if found := violations(parts[0], path.read_text(encoding="utf-8")):
            broken[str(path.relative_to(root))] = found
    assert broken == {}


@pytest.mark.parametrize(
    ("layer", "source"),
    [
        ("domain", "import sqlite3"),
        ("domain", "import streamlit"),
        ("domain", "from pipequote.infrastructure.db import connection"),
        ("domain", "from pipequote import infrastructure"),
        ("contracts", "import pipequote.domain"),
        ("ui", "from pipequote.infrastructure.db.connection import connect"),
    ],
)
def test_rule_detects_forbidden_imports(layer: str, source: str) -> None:
    assert violations(layer, source)
