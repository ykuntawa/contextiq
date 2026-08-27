"""
Tests for LLMProvider.embed() — the half of this that's pure (no network
call happens before the raise). The Ollama implementation's real embedding
call is live-verified separately (needs a running Ollama with
nomic-embed-text pulled), not unit-tested here.
"""
import pytest

from app.llm.anthropic import AnthropicLLMProvider
from app.llm.protocol import LLMProviderError


@pytest.mark.asyncio
async def test_anthropic_embed_raises_no_embeddings_api():
    provider = AnthropicLLMProvider(api_key="sk-fake", model="claude-3-5-sonnet-latest")

    with pytest.raises(LLMProviderError, match="no embeddings API"):
        await provider.embed(["hello world"])
