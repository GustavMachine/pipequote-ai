"""Tipos y reglas comunes a todos los contratos."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

type Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
"""Texto con contenido. Lo ausente se representa con `None`, nunca con una cadena vacía."""

type Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
type Id = Annotated[int, Field(gt=0)]
type QuantityE3 = Annotated[int, Field(gt=0, description="Cantidad en milésimos")]
type UnitPriceE4 = Annotated[int, Field(gt=0, description="Precio sin IGV, en diezmilésimos")]
type Minor = Annotated[int, Field(ge=0, description="Importe en centésimos")]
type BasisPoints = Annotated[int, Field(ge=0, le=10_000, description="1 % = 100")]
type Timestamp = AwareDatetime


class ContractModel(BaseModel):
    """Rechaza campos desconocidos y conversiones implícitas; es inmutable.

    El modo estricto impide, por ejemplo, que `12.0` o `"12"` pasen por un importe entero.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Envelope(ContractModel):
    """Cabecera de versión. Cada contrato añade su propio literal `contract`."""

    version: Literal["1.0"] = "1.0"
