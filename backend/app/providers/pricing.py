"""Model prices for cost estimates (USD per million tokens).

Estimates multiply provider-reported token usage by list prices; they are not
invoices (no caching, batch or regional discounts, no fast-mode premium).
Output tokens include thinking tokens, which are billed as output. A model
without a price here gets a cost of None ("unpriced"), never a guess: add
prices with a JSON file (`load_prices`) shaped like

    {"openai:gpt-example": {"input": 1.0, "output": 4.0, "source": "...", "as_of": "..."}}

Anthropic list prices below are first-party API rates for prompts up to the
tier boundary noted; sources and dates are recorded with each price.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from app.providers.base import Usage


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float
    source: str
    as_of: str
    note: str | None = None

    def cost(self, usage: Usage) -> float:
        return (
            usage.input_tokens * self.input_per_mtok + usage.output_tokens * self.output_per_mtok
        ) / 1_000_000


_ANTHROPIC = "Anthropic API list price (claude-api reference, cached 2026-11-03)"

BUILTIN_PRICES: Mapping[str, ModelPrice] = MappingProxyType(
    {
        "anthropic:claude-opus-5-5": ModelPrice(4.00, 20.00, _ANTHROPIC, "2026-11-03"),
        "anthropic:claude-sonnet-5-5": ModelPrice(2.00, 10.00, _ANTHROPIC, "2026-11-03"),
        "anthropic:claude-haiku-5-5": ModelPrice(
            0.10, 0.50, _ANTHROPIC, "2026-11-03", note="prompts up to 100K tokens"
        ),
        "anthropic:claude-opus-5": ModelPrice(5.00, 25.00, _ANTHROPIC, "2026-11-03"),
        "anthropic:claude-sonnet-5": ModelPrice(2.00, 10.00, _ANTHROPIC, "2026-11-03"),
        "anthropic:claude-haiku-4-5": ModelPrice(1.00, 5.00, _ANTHROPIC, "2026-11-03"),
        "anthropic:claude-fable-5-2": ModelPrice(8.00, 40.00, _ANTHROPIC, "2026-11-03"),
    }
)


def price_key(provider: str, model: str) -> str:
    return f"{provider}:{model}"


def load_prices(path: Path) -> dict[str, ModelPrice]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    prices: dict[str, ModelPrice] = {}
    for key, entry in raw.items():
        if key.startswith("_"):
            continue
        prices[key] = ModelPrice(
            float(entry["input"]),
            float(entry["output"]),
            str(entry.get("source", path.name)),
            str(entry.get("as_of", "unknown")),
            entry.get("note"),
        )
    return prices


def estimate_cost(
    provider: str,
    model: str,
    usage: Usage,
    extra: Mapping[str, ModelPrice] | None = None,
) -> float | None:
    """Estimated USD cost of `usage`, or None when the model has no known price."""
    key = price_key(provider, model)
    price = (extra or {}).get(key) or BUILTIN_PRICES.get(key)
    return None if price is None else price.cost(usage)
