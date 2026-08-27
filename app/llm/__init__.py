"""LLM provider package."""
from app.crypto import decrypt
from app.llm.protocol import ExtractionResult, FieldExtractionResult, LLMProvider, LLMProviderError
from app.models import TenantLLMConfig

__all__ = ["ExtractionResult", "FieldExtractionResult", "LLMProvider", "LLMProviderError", "get_llm_provider"]

_DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"


def get_llm_provider(config: TenantLLMConfig) -> LLMProvider:
    """
    Resolve a tenant's BYOK config into a concrete LLMProvider. Decrypts the
    stored API key transiently — never logged, never returned to a caller.
    """
    if config.provider == "anthropic":
        from app.llm.anthropic import AnthropicLLMProvider

        api_key = decrypt(config.api_key_encrypted)
        return AnthropicLLMProvider(
            api_key=api_key,
            model=config.model,
            max_output_tokens=config.max_output_tokens,
            max_citations=config.max_citations,
        )

    if config.provider == "ollama":
        from app.llm.ollama import OllamaLLMProvider

        return OllamaLLMProvider(
            base_url=config.base_url or _DEFAULT_OLLAMA_BASE_URL,
            model=config.model,
            max_output_tokens=config.max_output_tokens,
            max_citations=config.max_citations,
        )

    raise NotImplementedError(f"No LLMProvider implementation for provider={config.provider!r} yet")
