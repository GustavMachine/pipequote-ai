"""Lectura de valores sueltos. Ante una escritura ambigua devuelven `None`: no se adivina."""

import re
import unicodedata
from fractions import Fraction

from pipequote.contracts.enums import Uom

_PUNCTUATION = str.maketrans({"”": '"', "“": '"', "″": '"', "’": "'", "′": "'", "–": "-", "—": "-"})


def clean(raw: str) -> str:
    """Minúsculas, comillas rectas y espacios únicos. No cambia el significado."""
    text = unicodedata.normalize("NFC", raw).translate(_PUNCTUATION).replace("''", '"')
    return " ".join(text.casefold().split())


# Diámetros --------------------------------------------------------------------------------------

_VULGAR = {"¼": "1/4", "½": "1/2", "¾": "3/4", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}
_PREFIX = re.compile(r"^(?:nps|ø|diam\.?|diámetro) ?")
_SUFFIX = re.compile(r" ?(?:\"|pulg\.?|pulgadas?|in\.?|inch(?:es)?)$")
_INCHES = re.compile(r"\d+[ -]\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?")
_DN = re.compile(r"dn ?(\d+)")


def parse_nps(raw: str) -> tuple[str, bool] | None:
    """Diámetro en pulgadas como `NPS:1-1/2`, y si el texto decía que eran pulgadas.

    `4"` y `NPS 4` lo dicen. `4` y `Ø 4`, no: quien llama debe tratarlos como inferidos.
    """
    text = clean(raw)
    for symbol, fraction in _VULGAR.items():
        text = text.replace(symbol, f" {fraction}")
    text = " ".join(text.split())

    has_unit = text.startswith("nps") or _SUFFIX.search(text) is not None
    inches = _SUFFIX.sub("", _PREFIX.sub("", text)).strip()
    if not _INCHES.fullmatch(inches):
        return None

    parts = re.split(r"[ -]", inches.replace(",", "."))
    if any(part.endswith("/0") for part in parts):
        return None
    numbers = [Fraction(part) for part in parts]
    if len(numbers) == 2 and numbers[1] >= 1:
        return None  # «4 10/8» no es un diámetro
    value = sum(numbers, Fraction(0))
    if value <= 0 or value.denominator not in (1, 2, 4, 8):
        return None
    whole, rest = divmod(value, 1)
    return "NPS:" + "-".join(str(part) for part in (whole, rest) if part), has_unit


def parse_dn(raw: str) -> str | None:
    match = _DN.fullmatch(clean(raw))
    return f"DN:{int(match[1])}" if match and int(match[1]) else None


# Cantidades -------------------------------------------------------------------------------------

_NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
_GROUPED = {
    ".": re.compile(r"[1-9][0-9]{0,2}(?:\.[0-9]{3})+"),
    ",": re.compile(r"[1-9][0-9]{0,2}(?:,[0-9]{3})+"),
}


def parse_quantity_e3(raw: str) -> int | None:
    """Cantidad en milésimos, o `None` si es ilegible, cero o ambigua.

    `1.200` puede ser mil doscientos o uno con dos décimas según quién escriba: es ambigua.
    `0.500`, `12.5` y `1,200.50` solo admiten una lectura.
    """
    text = raw.strip()
    if not _NUMBER.fullmatch(text):
        return None
    separators = [char for char in text if char in ".,"]

    if not separators:
        number = text
    elif len(separators) == 1:
        if _GROUPED[separators[0]].fullmatch(text):
            return None
        number = text.replace(",", ".")
    elif len(set(separators)) == 1:
        if not _GROUPED[separators[0]].fullmatch(text):
            return None
        number = text.replace(separators[0], "")
    else:
        decimal = separators[-1]
        grouping = "," if decimal == "." else "."
        whole, _, rest = text.rpartition(decimal)
        if not _GROUPED[grouping].fullmatch(whole):
            return None
        number = f"{whole.replace(grouping, '')}.{rest}"

    thousandths = Fraction(number) * 1000
    return int(thousandths) if thousandths.denominator == 1 and thousandths > 0 else None


# Unidades ---------------------------------------------------------------------------------------

_UOM_ALIASES = {
    Uom.EA: "und;und.;unds;un;u;unid;unid.;unidad;unidades;pza;pza.;pzas;pieza;piezas;c/u;ea;pcs",
    Uom.M: "m;m.;mt;mts;mts.;metro;metros;ml;metro lineal;metros lineales",
    Uom.KG: "kg;kg.;kgs;kilo;kilos;kilogramo;kilogramos",
    Uom.M2: "m2;m²;metro cuadrado;metros cuadrados",
    Uom.SERVICE: "glb;glb.;global;serv;serv.;servicio;servicios",
}
_UOM_BY_ALIAS = {alias: uom for uom, names in _UOM_ALIASES.items() for alias in names.split(";")}


_COUNTED = re.compile(r"v[áa]lvulas?|bridas?|codos?|tees?|reducci[óo]n(?:es)?")


def parse_uom(raw: str) -> Uom | None:
    return _UOM_BY_ALIAS.get(clean(raw))


def counted_uom(raw: str) -> Uom | None:
    """Unidad de una cantidad escrita: también vale el nombre de lo que se cuenta.

    «10 válvulas» son unidades. «10 tubos» no dice nada: pueden ser piezas o metros.
    """
    return Uom.EA if _COUNTED.fullmatch(clean(raw)) else parse_uom(raw)
