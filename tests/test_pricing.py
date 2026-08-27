"""Tests for LLM usage cost estimation."""
from app.llm.pricing import estimate_cost_usd


def test_known_model_computes_cost():
    cost = estimate_cost_usd("claude-sonnet-5", input_tokens=1_000_000, output_tokens=1_000_000)

    assert cost == 3.00 + 15.00


def test_unknown_model_returns_zero():
    cost = estimate_cost_usd("some-future-model", input_tokens=1000, output_tokens=1000)

    assert cost == 0.0


def test_partial_token_counts_scale_linearly():
    cost = estimate_cost_usd("claude-haiku-4-5-20251001", input_tokens=500_000, output_tokens=0)

    assert cost == 0.40
