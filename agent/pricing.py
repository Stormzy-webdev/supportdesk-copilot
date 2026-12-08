"""Estimated API cost of a run, in USD.

On the claude-code engine nothing is billed per token (it uses the Claude
subscription); the estimate shows what the same run would cost on the API,
which is the number you'd budget with in production.

Prices are USD per million tokens (Anthropic list prices, Nov 2026). Check
https://platform.claude.com/docs/en/about-claude/pricing before relying on them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float

    @property
    def cache_write(self) -> float:
        # 5-minute cache writes cost 1.25x the base input price.
        return self.input * 1.25


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01),
}


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float | None:
    """`input_tokens` excludes cached tokens. Returns None for an unknown model."""
    price = PRICES.get(model)
    if price is None:
        return None
    total = (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read_tokens * price.cache_read
        + cache_write_tokens * price.cache_write
    )
    return round(total / 1_000_000, 6)
