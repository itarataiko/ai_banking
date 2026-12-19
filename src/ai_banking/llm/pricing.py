"""Prices in USD per million tokens, (input, output), standard tier, short prompts.

Checked on 2026-12-18 against developers.openai.com/api/docs/pricing and
platform.claude.com/docs/en/about-claude/pricing. Prices change: update this table, not the code.
A model missing here cannot be used, because every call must have a cost (non-negotiable 5).
"""

from decimal import Decimal

PRICES: dict[str, tuple[Decimal, Decimal]] = {
    # OpenAI
    "gpt-6-luna": (Decimal("0.10"), Decimal("0.50")),
    "gpt-6.1-terra": (Decimal("1.00"), Decimal("5.00")),
    "gpt-5.4-mini": (Decimal("0.75"), Decimal("4.50")),
    "gpt-5.4-nano": (Decimal("0.20"), Decimal("1.25")),
    "text-embedding-3-small": (Decimal("0.02"), Decimal("0")),
    "text-embedding-3-large": (Decimal("0.13"), Decimal("0")),
    # Anthropic (Haiku 5.5 price is for prompts up to 100,000 tokens; ours are far shorter)
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    # Test doubles cost nothing.
    "fake-chat": (Decimal("0"), Decimal("0")),
    "fake-judge": (Decimal("0"), Decimal("0")),
    "fake-agent": (Decimal("0"), Decimal("0")),
    "fake-embedding": (Decimal("0"), Decimal("0")),
}

MILLION = Decimal(1_000_000)


class UnknownModelError(ValueError):
    pass


def require_price(model: str) -> None:
    if model not in PRICES:
        raise UnknownModelError(f"no price for {model!r}; add it to ai_banking/llm/pricing.py")


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    require_price(model)
    price_in, price_out = PRICES[model]
    return (price_in * input_tokens + price_out * output_tokens) / MILLION
