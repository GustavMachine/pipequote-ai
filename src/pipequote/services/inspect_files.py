"""Muestra qué se lee de un archivo, sin guardar nada ni enviarlo a ningún servicio.

Uso: python -m pipequote.services.inspect_files <archivo> [<archivo> …]

Admite EML, PDF, XLSX, CSV y TXT.
"""

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from pipequote.domain.exceptions import CATALOG
from pipequote.infrastructure.documents import (
    ParsedFile,
    UnreadableFileError,
    identify,
    read_email,
    read_file,
)


def _show(name: str, parsed: ParsedFile) -> None:
    print(f"\n== {name} ({parsed.status}, {len(parsed.blocks)} bloques)")
    for block in parsed.blocks:
        print(f"{block.ref:>10}  " + block.text.replace("\n", "\n" + " " * 12))
    for warning in parsed.warnings:
        print(f"         !  {CATALOG[warning.code].label}: {warning.detail}")


def _read(name: str, content: bytes) -> None:
    try:
        _show(name, read_file(identify(name, content), content))
    except UnreadableFileError as error:
        print(f"\n== {name} (rechazado)\n         !  {error}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Muestra los bloques que se leen de un archivo.")
    parser.add_argument("files", type=Path, nargs="+")
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")  # la consola puede no admitir algún carácter
    for path in parser.parse_args(argv).files:
        content = path.read_bytes()
        if path.suffix.lower() != ".eml":
            _read(path.name, content)
            continue
        try:
            email = read_email(content)
        except UnreadableFileError as error:
            print(f"{path.name}: {error}", file=sys.stderr)
            return 1
        print(f"{path.name}: {email.subject} · {email.sender} · {email.sent_at}")
        _show("cuerpo del correo", email.body)
        for name, attachment in email.attachments:
            _read(name, attachment)
        for rejected in email.rejected:
            print(f"\n== {rejected.filename}\n         !  {rejected.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
