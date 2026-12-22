"""Modelos, precios y límites de `config/models.toml`."""

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

_CONFIG = Path(__file__).parents[4] / "config/models.toml"


@dataclass(frozen=True)
class Price:
    """USD por millón de tokens; es decir, millonésimos de USD por token."""

    input: Decimal
    cached_input: Decimal
    cache_write: Decimal
    output: Decimal


@dataclass(frozen=True)
class LlmSettings:
    base_model: str
    escalation_model: str
    reasoning_effort: str
    timeout_seconds: int
    max_output_tokens: int
    max_input_chars: int
    daily_budget_e6: int
    prices: Mapping[str, Price]

    def cost_e6(
        self,
        model: str,
        *,
        input_tokens: int,
        cached_tokens: int,
        cache_write_tokens: int,
        output_tokens: int,
    ) -> int:
        """Costo en millonésimos de USD, redondeado hacia arriba."""
        price = self.prices[model]
        fresh = input_tokens - cached_tokens - cache_write_tokens
        cost = (
            fresh * price.input
            + cached_tokens * price.cached_input
            + cache_write_tokens * price.cache_write
            + output_tokens * price.output
        )
        return math.ceil(cost)

    def worst_case_e6(self, model: str, input_chars: int) -> int:
        """Lo máximo que podría costar una llamada, antes de hacerla.

        Supone un token por cada dos caracteres, más de lo habitual en español, y la salida al tope.
        """
        price = self.prices[model]
        tokens = input_chars / Decimal(2)
        return math.ceil(
            tokens * max(price.input, price.cache_write) + self.max_output_tokens * price.output
        )


def load_settings(path: Path = _CONFIG) -> LlmSettings:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    extraction = dict(raw["extraction"])
    budget = Decimal(extraction.pop("daily_budget_usd"))
    prices = {
        model: Price(**{name: Decimal(value) for name, value in values.items()})
        for model, values in raw["models"].items()
    }
    settings = LlmSettings(**extraction, daily_budget_e6=int(budget * 1_000_000), prices=prices)
    for model in (settings.base_model, settings.escalation_model):
        if model not in prices:
            raise ValueError(f"falta el precio de {model} en {path.name}")
    return settings
