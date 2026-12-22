"""Archivos versionados que se generan desde código: escribirlos o comprobar que estén al día."""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

type Render = Callable[[], dict[str, str]]


def find_drift(expected: dict[str, str], directory: Path, pattern: str) -> list[str]:
    """Nombres de archivos que faltan, sobran o difieren de lo generado."""
    current = {path.name: path.read_text(encoding="utf-8") for path in directory.glob(pattern)}
    return sorted(
        name for name in expected.keys() | current.keys() if expected.get(name) != current.get(name)
    )


def run(
    render: Render,
    *,
    directory: Path,
    pattern: str,
    description: str | None,
    argv: list[str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--check", action="store_true", help="falla si hay diferencias")
    parser.add_argument("--dir", type=Path, default=directory)
    args = parser.parse_args(argv)

    expected = render()
    drift = find_drift(expected, args.dir, pattern)
    if args.check:
        if drift:
            print("Archivos desactualizados:", ", ".join(drift), file=sys.stderr)
        return 1 if drift else 0

    args.dir.mkdir(parents=True, exist_ok=True)
    for name in drift:
        if name in expected:
            (args.dir / name).write_text(expected[name], encoding="utf-8", newline="\n")
        else:
            (args.dir / name).unlink()
    print(f"{len(expected)} archivos en {args.dir} ({len(drift)} actualizados)")
    return 0
