"""
Per-model pricing for LLMUsageRecord.estimated_cost_usd. Platform config, not
tenant data — deliberately in code, not the DB. Prices are USD per million
tokens; must be kept up to date by hand as providers change pricing (an
estimate for budgeting, not a source of truth for actual billing).
"""

# (input_price_per_million, output_price_per_million)
_PRICING_PER_MILLION_TOKENS: dict[str, tuple[float, float]] = {
    "claude-sonnet-5": (3.00, 15.00),
    "claude-opus-5": (15.00, 75.00),
    "claude-haiku-4-5-20251001": (0.80, 4.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate cost for a call. Returns 0.0 for an unrecognized model rather than raising."""
    pricing = _PRICING_PER_MILLION_TOKENS.get(model)
    if pricing is None:
        return 0.0

    input_price, output_price = pricing
    return (input_tokens / 1_000_000) * input_price + (output_tokens / 1_000_000) * output_price
