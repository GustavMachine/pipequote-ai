"""Valores canónicos e importes en forma legible. Solo cambia la presentación."""

from pipequote.contracts.enums import Uom

_FORMATS = {
    "NPS": "NPS {}",
    "DN": "DN {}",
    "CLASS": "Class {}",
    "PN": "PN {}",
    "JIS": "JIS {}",
    "SCH": "SCH {}",
    "SCHS": "SCH {}S",
    "WALL": "{}",
    "API-TRIM": "API Trim {}",
    "TRIM-MAT": "{}",
    "EN10204": "EN 10204 {}",
}
# Los códigos de uso común (WN, RF, BW) se muestran tal cual, con su significado.
_TERMS = {
    "GATE": "Compuerta",
    "GLOBE": "Globo",
    "BALL": "Bola",
    "CHECK-SWING": "Retención tipo columpio",
    "WN": "WN (cuello soldable)",
    "SO": "SO (deslizante)",
    "BL": "BL (ciega)",
    "90-LR": "90° radio largo",
    "90-SR": "90° radio corto",
    "45-LR": "45° radio largo",
    "EQUAL": "Recta",
    "REDUCING": "Reductora",
    "CONCENTRIC": "Concéntrica",
    "ECCENTRIC": "Excéntrica",
    "SEAMLESS": "Sin costura",
    "WELDED": "Con costura",
    "FLG": "Bridados",
    "BW": "A tope (BW)",
    "BE": "Biselados (BE)",
    "PE": "Planos (PE)",
    "RF": "RF (resaltada)",
    "FF": "FF (plana)",
    "RTJ": "RTJ (junta anular)",
    "FULL": "Total",
    "REDUCED": "Reducido",
    "HANDWHEEL": "Volante",
    "LEVER": "Palanca",
    "GEAR": "Caja reductora",
}
UOM_LABELS = {Uom.EA: "und", Uom.M: "m", Uom.KG: "kg", Uom.M2: "m²", Uom.SERVICE: "serv."}


def show_value(value: str) -> str:
    """`SCH:40` como «SCH 40». Un sistema sin formato propio se antepone tal cual."""
    system, separator, rest = value.partition(":")
    if not separator:
        return _TERMS.get(value, value)
    return _FORMATS.get(system, system + " {}").format(rest)


def show_scaled(value: int, scale: int, decimals: int) -> str:
    """Entero escalado con un mínimo de `decimals`: (12500, 3, 0) es «12.5»."""
    whole, rest = divmod(value, 10**scale)
    digits = f"{rest:0{scale}d}".rstrip("0").ljust(decimals, "0")
    # Espacio duro como separador de miles: no se confunde con un decimal ni parte la cifra.
    shown = f"{whole:,}".replace(",", "\u00a0")
    return f"{shown}.{digits}" if digits else shown


def show_money(minor: int) -> str:
    return show_scaled(minor, 2, 2)


def show_percent(basis_points: int) -> str:
    return f"{show_scaled(basis_points, 2, 0)} %"
