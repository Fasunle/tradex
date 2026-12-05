"""Token usage and what it costs, in ``Decimal`` dollars.

Prices are list prices per million tokens (MTok). Check them against
https://platform.claude.com/docs/en/about-claude/pricing when they change; an unknown model is
refused (fail closed) rather than priced at zero, so the spend cap can't be bypassed.
Costs round **up** (toward more spend), so the cap trips early, never late.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from decimal import ROUND_CEILING, Decimal
from typing import Any

MTOK = Decimal(1_000_000)
_MICRO = Decimal("0.000001")


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """USD per MTok. Cache writes: 5-minute TTL = 1.25x input, 1-hour = 2x input."""

    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write_5m: Decimal
    cache_write_1h: Decimal
    web_search_per_1k: Decimal = Decimal(10)


PRICES: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(
        input=Decimal(4),
        output=Decimal(20),
        cache_read=Decimal("0.20"),
        cache_write_5m=Decimal(5),
        cache_write_1h=Decimal(8),
    ),
    # Prompts of <= 100K tokens; research prompts stay well below that.
    "claude-haiku-5-5": ModelPrice(
        input=Decimal("0.10"),
        output=Decimal("0.50"),
        cache_read=Decimal("0.01"),
        cache_write_5m=Decimal("0.125"),
        cache_write_1h=Decimal("0.20"),
    ),
}


class UnknownModelError(KeyError):
    """No price for this model: refuse to call it rather than count it as free."""


def price_for(model: str, prices: dict[str, ModelPrice] | None = None) -> ModelPrice:
    table = PRICES if prices is None else prices
    try:
        return table[model]
    except KeyError:
        raise UnknownModelError(f"no price for model {model!r}; add it to PRICES") from None


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    web_searches: int = 0
    web_fetches: int = 0

    @classmethod
    def from_api(cls, usage: Any) -> TokenUsage:
        """From an SDK ``Usage`` object (fields may be ``None``)."""
        write_total = usage.cache_creation_input_tokens or 0
        split = getattr(usage, "cache_creation", None)
        write_1h = (split.ephemeral_1h_input_tokens or 0) if split is not None else 0
        server = getattr(usage, "server_tool_use", None)
        return cls(
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_5m_tokens=write_total - write_1h,
            cache_write_1h_tokens=write_1h,
            web_searches=(server.web_search_requests or 0) if server is not None else 0,
            web_fetches=(server.web_fetch_requests or 0) if server is not None else 0,
        )

    @property
    def total_input_tokens(self) -> int:
        """Everything the model read: uncached + cache reads + cache writes."""
        return (
            self.input_tokens
            + self.cache_read_tokens
            + self.cache_write_5m_tokens
            + self.cache_write_1h_tokens
        )

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            *(getattr(self, f.name) + getattr(other, f.name) for f in fields(TokenUsage))
        )

    def cost(self, price: ModelPrice) -> Decimal:
        tokens = (
            self.input_tokens * price.input
            + self.output_tokens * price.output
            + self.cache_read_tokens * price.cache_read
            + self.cache_write_5m_tokens * price.cache_write_5m
            + self.cache_write_1h_tokens * price.cache_write_1h
        ) / MTOK
        searches = self.web_searches * price.web_search_per_1k / 1000
        return round_up(tokens + searches)


def round_up(amount: Decimal) -> Decimal:
    return amount.quantize(_MICRO, rounding=ROUND_CEILING)


def worst_case_cost(
    price: ModelPrice, *, input_tokens: int, max_output_tokens: int, web_searches: int = 0
) -> Decimal:
    """Upper bound for one request: every input token uncached, the full output budget used."""
    return TokenUsage(
        input_tokens=input_tokens, output_tokens=max_output_tokens, web_searches=web_searches
    ).cost(price)
