"""Genera el catálogo ficticio: productos, precios, stock, servicios, clientes y usuarios.

Solo crea combinaciones permitidas por familia, no un producto cartesiano. La variación depende
de una huella del SKU, no de un generador aleatorio: añadir un producto no altera los precios,
existencias ni huecos de los demás.

Los precios salen de una fórmula inventada y NO son una referencia de mercado.
"""

import csv
import hashlib
import io
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipequote import generated_files

# Fecha en la que transcurre la demostración; los vencimientos se definen respecto de ella.
DEMO_DATE = "2026-12-18"
VALID_PRICE = ("2026-12-01", "2027-01-31")
EXPIRED_PRICE = ("2026-06-01", "2026-11-30")
FRESH_STOCK = "2026-12-17T23:00:00Z"
OLD_STOCK = "2026-09-01T23:00:00Z"

# Porcentaje de productos con cada hueco deliberado.
GAPS = {"no_price": 5, "expired_price": 5, "pen_price": 3, "no_stock": 6, "old_stock": 5}
NO_CERTIFICATE_PERCENT = 8

# Los precios en soles usan un factor inventado; el sistema no convierte monedas.
PEN_PERCENT = 370

# SKU que usan los escenarios de docs/10: sin huecos y con precio fijo (en diezmilésimos).
PINNED = {
    "DEMO-FLANGE-WN-4-150-RF-S40-A105": 385_000,
    "DEMO-PIPE-4-S40-A106B": 247_500,
}

BRANDS = ("Nortubo Demo", "Valmark Demo", "Aceronda Demo")
SIZES = ("1/2", "3/4", "1", "1-1/2", "2", "3", "4", "6", "8", "10", "12")
VALVE_SIZES = ("2", "3", "4", "6", "8")
STAINLESS_SIZES = ("1", "2", "3", "4", "6")
REDUCTIONS = (
    ("2", "1"),
    ("2", "1-1/2"),
    ("3", "2"),
    ("4", "2"),
    ("4", "3"),
    ("6", "4"),
    ("8", "6"),
    ("10", "8"),
    ("12", "10"),
)

# Factores inventados. Enteros, para que el resultado sea idéntico en cualquier plataforma.
SIZE_FACTOR = {
    "1/2": 10,
    "3/4": 13,
    "1": 18,
    "1-1/4": 24,
    "1-1/2": 29,
    "2": 40,
    "2-1/2": 58,
    "3": 75,
    "4": 110,
    "5": 160,
    "6": 210,
    "8": 340,
    "10": 520,
    "12": 730,
}
BASE_CENTS = {"VALVE": 900, "PIPE": 22, "FLANGE": 35, "ELBOW": 24, "TEE": 38, "REDUCER": 27}
CLASS_PERCENT = {"CLASS:150": 100, "CLASS:300": 160, "CLASS:600": 310}
SCHEDULE_PERCENT = {
    "SCHS:10": 80,
    "SCHS:40": 105,
    "SCH:40": 100,
    "WALL:STD": 95,
    "SCH:80": 145,
    "SCH:160": 230,
}
STAINLESS_PERCENT = {"304L": 330, "316L": 450, "CF3M": 420}

ATTRIBUTES = (
    "type",
    "nps",
    "nps_2",
    "class",
    "schedule",
    "material",
    "manufacture",
    "ends",
    "face",
    "trim",
    "bore",
    "operation",
    "design_std",
    "dim_std",
    "certificate",
)


@dataclass(frozen=True)
class Product:
    sku: str
    category: str
    description: str
    attributes: dict[str, str]
    uom: str = "EA"
    brand: str = field(default="")


def bucket(sku: str, topic: str, size: int = 100) -> int:
    """Número estable entre 0 y size - 1 para cada SKU y tema."""
    digest = hashlib.sha256(f"{topic}:{sku}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % size


def _product(category: str, parts: list[str], description: str, **attributes: str) -> Product:
    sku = "-".join(["DEMO", category, *parts]).replace("/", "_")
    attributes = {key.rstrip("_"): value for key, value in attributes.items()}
    if sku in PINNED or bucket(sku, "certificate") >= NO_CERTIFICATE_PERCENT:
        attributes["certificate"] = "EN10204:3.1"
    uom = "M" if category == "PIPE" else "EA"
    return Product(sku, category, description, attributes, uom, BRANDS[bucket(sku, "brand", 3)])


def _short(value: str) -> str:
    """Forma abreviada de un schedule para el SKU: SCH:40 → S40, SCHS:40 → S40S."""
    system, _, number = value.partition(":")
    return {"SCH": f"S{number}", "SCHS": f"S{number}S"}.get(system, number)


def _label(value: str) -> str:
    system, _, number = value.partition(":")
    return {"SCH": f"SCH {number}", "SCHS": f"SCH {number}S"}.get(system, number)


def _pipes() -> Iterator[Product]:
    def pipe(nps: str, schedule: str, material: str, manufacture: str, std: str) -> Product:
        grade = material.removeprefix("ASTM:")
        made = "sin costura" if manufacture == "SEAMLESS" else "con costura"
        return _product(
            "PIPE",
            [nps, _short(schedule), grade.replace("-", "")],
            f"Tubo NPS {nps} {_label(schedule)} {grade} {made}",
            nps=f"NPS:{nps}",
            schedule=schedule,
            material=material,
            manufacture=manufacture,
            ends="BE" if SIZE_FACTOR[nps] >= SIZE_FACTOR["2"] else "PE",
            dim_std=std,
        )

    for nps in SIZE_FACTOR:
        for schedule in ("SCH:40", "SCH:80"):
            yield pipe(nps, schedule, "ASTM:A106-B", "SEAMLESS", "ASME:B36.10M")
    for nps in ("1", "2", "3", "4", "6"):
        yield pipe(nps, "SCH:160", "ASTM:A106-B", "SEAMLESS", "ASME:B36.10M")
    yield pipe("12", "WALL:STD", "ASTM:A106-B", "SEAMLESS", "ASME:B36.10M")
    for nps in ("2", "2-1/2", "3", "4", "5", "6", "8", "10", "12"):
        yield pipe(nps, "SCH:40", "ASTM:A53-B", "WELDED", "ASME:B36.10M")
    for grade in ("TP304L", "TP316L"):
        for nps in ("1/2", "1", "1-1/2", "2", "3", "4", "6", "8"):
            for schedule in ("SCHS:10", "SCHS:40"):
                yield pipe(nps, schedule, f"ASTM:A312-{grade}", "SEAMLESS", "ASME:B36.19M")


def _flanges() -> Iterator[Product]:
    def flange(
        kind: str, nps: str, rating: str, material: str, face: str = "RF", schedule: str = ""
    ) -> Product:
        grade = material.removeprefix("ASTM:")
        parts = [kind, nps, rating, face, *([_short(schedule)] if schedule else [])]
        extra = {"schedule": schedule} if schedule else {}
        return _product(
            "FLANGE",
            [*parts, grade.replace("-", "")],
            " ".join(
                [f"Brida {kind} NPS {nps} Class {rating} {face}"]
                + ([_label(schedule)] if schedule else [])
                + [grade]
            ),
            type=kind,
            nps=f"NPS:{nps}",
            class_=f"CLASS:{rating}",
            face=face,
            material=material,
            dim_std="ASME:B16.5",
            **extra,
        )

    for nps in SIZES:
        for rating in ("150", "300"):
            yield flange("WN", nps, rating, "ASTM:A105", schedule="SCH:40")
            yield flange("SO", nps, rating, "ASTM:A105")
            yield flange("BL", nps, rating, "ASTM:A105")
        yield flange("WN", nps, "600", "ASTM:A105", schedule="SCH:80")
    for nps in ("2", "3", "4", "6"):
        yield flange("WN", nps, "600", "ASTM:A105", face="RTJ", schedule="SCH:80")
    for grade in ("F304L", "F316L"):
        for nps in STAINLESS_SIZES:
            yield flange("WN", nps, "150", f"ASTM:A182-{grade}", schedule="SCHS:40")
            yield flange("BL", nps, "150", f"ASTM:A182-{grade}")


def _fittings() -> Iterator[Product]:
    def fitting(
        category: str, kind: str, name: str, sizes: tuple[str, ...], schedule: str, material: str
    ) -> Product:
        grade = material.removeprefix("ASTM:")
        extra = {"nps_2": f"NPS:{sizes[-1]}"} if category != "ELBOW" else {}
        shown = sizes if category != "TEE" or sizes[0] != sizes[-1] else sizes[:1]
        return _product(
            category,
            [kind, *shown, _short(schedule), grade.replace("-", "")],
            f"{name} NPS {' x '.join(shown)} {_label(schedule)} {grade}",
            type=kind,
            nps=f"NPS:{sizes[0]}",
            schedule=schedule,
            material=material,
            manufacture="SEAMLESS",
            ends="BW",
            dim_std="ASME:B16.9",
            **extra,
        )

    steel = "ASTM:A234-WPB"
    stainless = ("ASTM:A403-WP304L", "ASTM:A403-WP316L")

    for nps in SIZES:
        for schedule in ("SCH:40", "SCH:80"):
            yield fitting("ELBOW", "90-LR", "Codo 90° radio largo", (nps,), schedule, steel)
        yield fitting("ELBOW", "45-LR", "Codo 45° radio largo", (nps,), "SCH:40", steel)
    for nps in ("2", "3", "4", "6"):
        yield fitting("ELBOW", "90-SR", "Codo 90° radio corto", (nps,), "SCH:40", steel)
    for nps in ("1", "2", "3", "4", "6", "8", "10", "12"):
        for schedule in ("SCH:40", "SCH:80"):
            yield fitting("TEE", "EQUAL", "Tee recta", (nps, nps), schedule, steel)
    for pair in REDUCTIONS:
        yield fitting("TEE", "REDUCING", "Tee reductora", pair, "SCH:40", steel)
        for schedule in ("SCH:40", "SCH:80"):
            yield fitting("REDUCER", "CONCENTRIC", "Reducción concéntrica", pair, schedule, steel)
        yield fitting("REDUCER", "ECCENTRIC", "Reducción excéntrica", pair, "SCH:40", steel)
    for material in stainless:
        for nps in STAINLESS_SIZES:
            for schedule in ("SCHS:10", "SCHS:40"):
                yield fitting("ELBOW", "90-LR", "Codo 90° radio largo", (nps,), schedule, material)
            yield fitting("TEE", "EQUAL", "Tee recta", (nps, nps), "SCHS:40", material)
        for pair in REDUCTIONS[:6]:
            yield fitting(
                "REDUCER", "CONCENTRIC", "Reducción concéntrica", pair, "SCHS:40", material
            )


def _valves() -> Iterator[Product]:
    def valve(
        kind: str, nps: str, rating: str, material: str, trim: str, std: str, **extra: str
    ) -> Product:
        name = {"GATE": "compuerta", "GLOBE": "globo", "BALL": "bola"}.get(
            kind, "retención tipo columpio"
        )
        grade = material.removeprefix("ASTM:")
        suffix = {"FULL": ["FB"], "REDUCED": ["RB"]}.get(extra.get("bore", ""), [])
        large = SIZE_FACTOR[nps] >= SIZE_FACTOR["8"]
        if kind == "BALL":
            extra["operation"] = "GEAR" if large else "LEVER"
        elif kind != "CHECK-SWING":
            extra["operation"] = "HANDWHEEL"
        return _product(
            "VALVE",
            [kind, nps, rating, *suffix, grade.replace("-", "")],
            f"Válvula {name} NPS {nps} Class {rating} RF {grade}",
            type=kind,
            nps=f"NPS:{nps}",
            class_=f"CLASS:{rating}",
            material=material,
            ends="FLG",
            face="RF",
            trim=trim,
            design_std=std,
            dim_std="ASME:B16.10",
            **extra,
        )

    wcb, cf3m = "ASTM:A216-WCB", "ASTM:A351-CF3M"
    soft = "TRIM-MAT:316/PTFE"
    for nps in VALVE_SIZES:
        for rating in ("150", "300", "600"):
            yield valve("GATE", nps, rating, wcb, "API-TRIM:8", "API:600")
        for rating in ("150", "300"):
            yield valve("GLOBE", nps, rating, wcb, "API-TRIM:8", "ASME:B16.34")
            yield valve("CHECK-SWING", nps, rating, wcb, "API-TRIM:8", "API:594")
            yield valve("BALL", nps, rating, wcb, soft, "API:608", bore="FULL")
            yield valve("BALL", nps, rating, wcb, soft, "API:608", bore="REDUCED")
        yield valve("GATE", nps, "150", cf3m, "API-TRIM:12", "API:603")
        yield valve("BALL", nps, "150", cf3m, soft, "API:608", bore="FULL")


def _second_brand(products: list[Product]) -> Iterator[Product]:
    """Copias con otra marca: provocan varios candidatos exactos (MULTIPLE_EXACT)."""
    wanted = {
        "DEMO-ELBOW-90-LR-4-S40-A234WPB",
        "DEMO-ELBOW-90-LR-6-S40-A234WPB",
        "DEMO-FLANGE-BL-6-150-RF-A105",
        "DEMO-PIPE-6-S40-A106B",
        "DEMO-TEE-EQUAL-4-S40-A234WPB",
        "DEMO-VALVE-GATE-6-150-A216WCB",
    }
    for product in products:
        if product.sku in wanted:
            other = BRANDS[(BRANDS.index(product.brand) + 1) % len(BRANDS)]
            yield Product(
                f"{product.sku}-ALT",
                product.category,
                product.description,
                product.attributes,
                product.uom,
                other,
            )


def build_products() -> list[Product]:
    products = [*_pipes(), *_flanges(), *_fittings(), *_valves()]
    products += _second_brand(products)
    return sorted(products, key=lambda product: product.sku)


def price_e4(product: Product) -> int:
    """Precio ficticio en diezmilésimos, redondeado al centésimo."""
    if product.sku in PINNED:
        return PINNED[product.sku]
    attributes = product.attributes
    cents = BASE_CENTS[product.category] * SIZE_FACTOR[attributes["nps"].removeprefix("NPS:")]
    percents = [
        CLASS_PERCENT.get(attributes.get("class", ""), 100),
        SCHEDULE_PERCENT.get(attributes.get("schedule", ""), 100),
        next((p for grade, p in STAINLESS_PERCENT.items() if grade in attributes["material"]), 100),
        94 + bucket(product.sku, "price", 13),
    ]
    for percent in percents:
        cents = cents * percent // 100
    return cents * 100


def gap(product: Product) -> str | None:
    """Hueco deliberado del producto, como máximo uno."""
    if product.sku in PINNED:
        return None
    value, start = bucket(product.sku, "gap"), 0
    for name, percent in GAPS.items():
        start += percent
        if value < start:
            return name
    return None


SERVICES = (
    # código, nombre, unidad, precio en diezmilésimos (None: se cotiza manualmente)
    ("DEMO-SRV-PAINT-EPOXY", "Pintura epóxica", "M2", None),
    ("DEMO-SRV-GALVANIZING", "Galvanizado en caliente", "KG", None),
    ("DEMO-SRV-TRANSPORT", "Transporte a destino", "SERVICE", None),
    ("DEMO-SRV-CERT-31", "Emisión de certificado EN 10204 3.1", "EA", 150_000),
    ("DEMO-SRV-CERT-32", "Certificación EN 10204 3.2 con tercero", "SERVICE", None),
    ("DEMO-SRV-HYDROTEST", "Prueba hidrostática", "EA", 450_000),
    ("DEMO-SRV-PMI", "Identificación positiva de material (PMI)", "EA", 120_000),
    ("DEMO-SRV-CUTTING", "Corte de tubería", "EA", 60_000),
    ("DEMO-SRV-BEVELING", "Biselado de extremos", "EA", 90_000),
    ("DEMO-SRV-PACKING", "Embalaje especial", "SERVICE", None),
)
CUSTOMERS = (
    "Minera Cerro Ficticio",
    "Pesquera Ejemplo del Norte",
    "Agroindustria Demostración",
    "Constructora Muestra",
    "Energía Imaginaria",
)
USERS = (
    ("Demo Comercial", "SALES"),
    ("Demo Técnico", "TECHNICAL"),
    ("Demo Aprobador", "APPROVER"),
)
DISCOUNTS = (("SALES", 500, 300), ("TECHNICAL", 0, 0), ("APPROVER", 1500, 1000))


def _csv(header: tuple[str, ...], rows: list[tuple[Any, ...]]) -> str:
    """CSV con `None` como celda vacía, que la carga interpreta como NULL."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def render_catalog() -> dict[str, str]:
    source = f"Lista sintética de demostración {DEMO_DATE}"
    products: list[tuple[Any, ...]] = []
    prices: list[tuple[Any, ...]] = []
    stock: list[tuple[Any, ...]] = []
    for number, product in enumerate(build_products(), start=1):
        missing = gap(product)
        products.append(
            (
                number,
                product.sku,
                product.category,
                product.description,
                product.brand,
                product.uom,
                1,  # is_active
                1,  # is_synthetic
                *(product.attributes.get(code) for code in ATTRIBUTES),
            )
        )
        if missing != "no_price":
            validity = EXPIRED_PRICE if missing == "expired_price" else VALID_PRICE
            currency, amount = "USD", price_e4(product)
            if missing == "pen_price":
                currency, amount = "PEN", amount * PEN_PERCENT // 100
            prices.append((number, None, currency, amount, *validity, source))
        if missing != "no_stock":
            units = bucket(product.sku, "stock", 60) + (10 if product.sku in PINNED else 0)
            quantity = units * (6000 if product.uom == "M" else 1000)
            if product.sku in PINNED:
                quantity = max(quantity, 120_000)
            as_of = OLD_STOCK if missing == "old_stock" else FRESH_STOCK
            stock.append((number, "Almacén Demo", quantity, as_of))
    for number, (*_, service_price) in enumerate(SERVICES, start=1):
        if service_price is not None:
            prices.append((None, number, "USD", service_price, *VALID_PRICE, source))

    return {
        "product.csv": _csv(
            (
                "product_id",
                "sku",
                "category_code",
                "description",
                "brand",
                "uom",
                "is_active",
                "is_synthetic",
                *ATTRIBUTES,
            ),
            products,
        ),
        "price.csv": _csv(
            (
                "product_id",
                "service_id",
                "currency",
                "unit_price_e4",
                "valid_from",
                "valid_to",
                "source_label",
            ),
            prices,
        ),
        "stock.csv": _csv(("product_id", "warehouse", "quantity_e3", "as_of"), stock),
        "service.csv": _csv(
            ("service_id", "code", "name_es", "uom", "is_synthetic"),
            [(n, code, name, uom, 1) for n, (code, name, uom, _) in enumerate(SERVICES, start=1)],
        ),
        "customer.csv": _csv(
            ("customer_id", "name", "tax_id", "is_synthetic"),
            [(n, name, f"RUC-DEMO-{n:04d}", 1) for n, name in enumerate(CUSTOMERS, start=1)],
        ),
        "app_user.csv": _csv(
            ("user_id", "display_name", "role", "is_simulated"),
            [(n, name, role, 1) for n, (name, role) in enumerate(USERS, start=1)],
        ),
        "discount_policy.csv": _csv(("role", "max_line_bp", "max_global_bp"), list(DISCOUNTS)),
    }


def main(argv: list[str] | None = None) -> int:
    return generated_files.run(
        render_catalog,
        directory=Path("data/synthetic"),
        pattern="*.csv",
        description="Genera los datos ficticios de demostración.",
        argv=argv,
    )


if __name__ == "__main__":
    sys.exit(main())
