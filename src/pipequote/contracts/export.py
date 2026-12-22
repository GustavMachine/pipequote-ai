"""Genera los esquemas JSON versionados, o comprueba que estén al día con `--check`."""

import json
import sys
from pathlib import Path

from pipequote import generated_files
from pipequote.contracts import CONTRACTS


def render_schemas() -> dict[str, str]:
    return {
        f"{name}.schema.json": json.dumps(
            model.model_json_schema(), ensure_ascii=False, indent=2, sort_keys=True
        )
        + "\n"
        for name, model in CONTRACTS.items()
    }


def main(argv: list[str] | None = None) -> int:
    return generated_files.run(
        render_schemas,
        directory=Path("schemas"),
        pattern="*.schema.json",
        description=__doc__,
        argv=argv,
    )


if __name__ == "__main__":
    sys.exit(main())
