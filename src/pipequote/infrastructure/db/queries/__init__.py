"""Consultas SQL en archivos propios, para leerlas y probarlas como SQL."""

from functools import cache
from pathlib import Path


@cache
def load_query(name: str) -> str:
    return (Path(__file__).parent / f"{name}.sql").read_text(encoding="utf-8")
