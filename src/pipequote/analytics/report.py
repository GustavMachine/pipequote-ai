"""Prepara el informe de Power BI en `data/local/powerbi`, listo para abrir.

Uso:
  python -m pipequote.analytics.report                             actividad simulada
  python -m pipequote.analytics.report --database data/local/app.db   tus solicitudes
  python -m pipequote.analytics.report --save                      guarda en el repositorio lo que
                                                                   cambiaste en Power BI Desktop

Power BI necesita la ruta completa de los datos. Por eso se trabaja sobre una copia: ni la ruta de
tu equipo ni los datos reales llegan al repositorio. Si la copia ya existe, solo se renuevan los
datos; `--reset` descarta tus cambios y vuelve a copiar el informe.
"""

import argparse
import re
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

from pipequote.analytics.export import export_tables
from pipequote.analytics.history import simulate
from pipequote.infrastructure.db.connection import connect
from pipequote.infrastructure.db.migrate import migrate
from pipequote.infrastructure.db.seed import seed

_ROOT = Path(__file__).parents[3]
TEMPLATE = _ROOT / "powerbi"
OUTPUT = _ROOT / "data/local/powerbi"
_PROJECT = "PipeQuote.pbip"
_PARTS = (_PROJECT, "PipeQuote.Report", "PipeQuote.SemanticModel")
_PARAMETER = Path("PipeQuote.SemanticModel/definition/expressions.tmdl")
_PLACEHOLDER = "C:\\PipeQuote\\"
_FOLDER = re.compile(r'(?<=^expression Carpeta = ")[^"]*', re.MULTILINE)

_SIMULATED = "DATOS SINTÉTICOS · Pedidos, decisiones y fechas simulados: no mide el rendimiento"
_SYNTHETIC = "DATOS SINTÉTICOS"
_REAL = "INCLUYE SOLICITUDES REALES · No publicar"


@contextmanager
def simulated() -> Iterator[sqlite3.Connection]:
    with closing(connect(":memory:")) as connection, tempfile.TemporaryDirectory() as originals:
        migrate(connection)
        seed(connection, _ROOT / "data")
        simulate(connection, Path(originals))
        yield connection


def write_data(connection: sqlite3.Connection, directory: Path, notice: str | None = None) -> None:
    """`notice` es el rótulo que llevan todas las páginas; sin él, se deduce de los datos."""
    (real,) = connection.execute("SELECT count(*) FROM request WHERE is_synthetic = 0").fetchone()
    notice = notice or (_REAL if real else _SYNTHETIC)
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in (export_tables(connection) | {"about.csv": f'notice\n"{notice}"\n'}).items():
        (directory / name).write_text(text, encoding="utf-8", newline="\n")


def copy_project(source: Path, target: Path, folder: str) -> None:
    """Copia el proyecto y deja en él esa carpeta de datos. Los ajustes locales no se copian."""
    for part in _PARTS:
        if (source / part).is_dir():
            shutil.rmtree(target / part, ignore_errors=True)
            shutil.copytree(source / part, target / part, ignore=shutil.ignore_patterns(".pbi"))
        else:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / part, target / part)
    path = target / _PARAMETER
    text, count = _FOLDER.subn(lambda _: folder, path.read_text(encoding="utf-8"))
    if count != 1:
        raise ValueError(f"{path.name} no define la carpeta de datos")
    path.write_text(text, encoding="utf-8", newline="\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepara el informe de Power BI.")
    parser.add_argument("--database", type=Path, help="por omisión, actividad simulada")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reset", action="store_true", help="vuelve a copiar el informe")
    group.add_argument("--save", action="store_true", help="guarda el informe en el repositorio")
    args = parser.parse_args(argv)

    output: Path = args.output.resolve()
    if args.save:
        if not (output / _PROJECT).exists():
            print(f"No hay ningún informe en {output}", file=sys.stderr)
            return 1
        copy_project(output, TEMPLATE, _PLACEHOLDER)
        print(TEMPLATE)
        return 0

    if args.database is None:
        with simulated() as connection:
            write_data(connection, output / "datos", _SIMULATED)
    elif not args.database.exists():
        print(f"No existe {args.database}", file=sys.stderr)
        return 1
    else:
        with closing(connect(args.database)) as connection:
            migrate(connection)
            write_data(connection, output / "datos")
    if args.reset or not (output / _PROJECT).exists():
        copy_project(TEMPLATE, output, f"{output / 'datos'}\\")
    print(output / _PROJECT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
