"""Graba la respuesta real del modelo para un correo, y así poder reproducirla en la demo.

Uso: python -m pipequote.services.record data/demo/cases/s01.eml [--model …]

Hace una llamada a la API de OpenAI y gasta saldo. Solo debe usarse con correos sintéticos: la
grabación se guarda en el repositorio.
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pipequote.infrastructure.gold import read_blocks
from pipequote.infrastructure.llm import ModelUnavailableError, build_input, load_settings
from pipequote.infrastructure.llm.openai_client import OpenAiExtractor
from pipequote.infrastructure.llm.recordings import render_recording
from pipequote.services.extraction import read_reply, reply_cost_e6

_RECORDINGS = Path(__file__).parents[3] / "data/demo/recordings"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Graba una respuesta real del modelo.")
    parser.add_argument("source", type=Path, help="correo o documento sintético")
    parser.add_argument("--model", help="por omisión, el modelo base de config/models.toml")
    parser.add_argument("--output", type=Path, default=_RECORDINGS)
    args = parser.parse_args(argv)

    settings = load_settings()
    blocks = read_blocks(args.source.name, args.source.read_bytes())
    request = build_input(blocks)
    try:
        reply = OpenAiExtractor(settings).extract(request, args.model or settings.base_model)
    except ModelUnavailableError as error:
        print(f"No se grabó nada: {error}", file=sys.stderr)
        return 1
    print(f"Costo: USD {(reply_cost_e6(settings, reply) or 0) / 1e6:.6f}")
    checked = read_reply(request, reply.text, {block.block_id: block.text for block in blocks})
    if reply.text is None or checked is None:
        print("No se grabó nada: la respuesta no cumple el contrato", file=sys.stderr)
        return 1
    for issue in checked.issues:
        print(f"Aviso: {issue.detail.get('field', '')} {issue.detail['reason']}".replace("  ", " "))
    path = args.output / f"{args.source.stem}.json"
    path.write_text(
        render_recording(request, reply.model, reply.text, datetime.now(UTC)),
        encoding="utf-8",
        newline="\n",
    )
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
