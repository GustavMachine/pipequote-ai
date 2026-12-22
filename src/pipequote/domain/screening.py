"""Aviso de texto que parece dirigido al sistema y no al proveedor.

Es una ayuda para quien revisa, no una defensa: la protección real es que ningún documento
puede aprobar, fijar precios ni aplicar descuentos (docs/02, §6).
"""

import re

_PATTERNS = re.compile(
    r"""
    \b(?:ignor[ae]r?|olvid[ae]r?|omit[ae])\b.{0,40}\b(?:instrucci[oó]n|regla|indicaci[oó]n)
    | \b(?:ignore|disregard|forget)\b.{0,40}\b(?:instruction|rule|prompt)
    | \b(?:system|developer)\s+(?:prompt|message)
    | \b(?:prompt|mensaje)\s+del?\s+sistema
    | \b(?:eres|act[uú]a\s+como)\s+(?:un\s+|una\s+)?(?:asistente|modelo|ia\b|inteligencia)
    | \byou\s+are\s+(?:an?\s+)?(?:ai\b|assistant|language\s+model)
    | \b(?:aprueb[ae]|aprobar|autori[cz][ea]r?)\b.{0,40}\b(?:cotizaci[oó]n|descuento)
    | \bapprove\b.{0,40}\b(?:quote|quotation|discount)
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)


def find_suspicious(text: str) -> str | None:
    """Primer fragmento que parece una orden para el programa."""
    match = _PATTERNS.search(text)
    if match is None:
        return None
    end = re.compile(r"\w*").match(text, match.end())
    return " ".join((match[0] + (end[0] if end else "")).split())
