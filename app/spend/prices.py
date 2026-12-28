"""Model prices, read from `prices.yaml` beside this file, and what one call costs.

Costs are whole micro-dollars (a millionth of a US dollar): a price per million tokens
times a token count is micro-dollars exactly, and an integer can't drift as it adds up.
"""

import math
from datetime import date
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, Field

PRICES_PATH: Final = Path(__file__).with_name("prices.yaml")


class ModelPrice(BaseModel):
    """One model's price in US dollars per million tokens, with where it came from."""

    input: float = Field(ge=0)
    cache_read: float = Field(ge=0)
    output: float = Field(ge=0)
    source: str = Field(min_length=1)
    checked: date


class PricesFile(BaseModel):
    models: dict[str, ModelPrice]


class UnknownModelPriceError(LookupError):
    def __init__(self, price_id: str) -> None:
        super().__init__(
            f"MODEL_PRICE_ID {price_id!r} has no price in {PRICES_PATH.name}: add its entry, "
            "with a source and the date it was checked, before any paid call."
        )


def price_for(price_id: str, path: Path = PRICES_PATH) -> ModelPrice:
    """The price of `price_id`. Without one the cap can't count, so no call is made."""
    prices = PricesFile.model_validate(yaml.safe_load(path.read_text()))
    price = prices.models.get(price_id)
    if price is None:
        raise UnknownModelPriceError(price_id)
    return price


def call_cost_microusd(price: ModelPrice, input_tokens: int, output_tokens: int) -> int:
    """What one call cost, rounded up so the cap errs high."""
    return math.ceil(input_tokens * price.input + output_tokens * price.output)
