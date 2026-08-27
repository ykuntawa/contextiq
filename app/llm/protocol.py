"""Protocol definition for LLM providers used in field extraction."""
from dataclasses import dataclass
from typing import Any, Protocol


class LLMProviderError(Exception):
    """
    Raised by any LLMProvider implementation when the underlying API call
    fails (bad key, rate limit, network error, etc.) — callers catch this
    one type regardless of which concrete provider/SDK raised the original
    error, and turn it into a clean HTTP error instead of an unhandled crash.
    """


@dataclass
class FieldExtractionResult:
    value: str
    confidence: float


@dataclass
class ReasoningResult:
    """A free-form reasoning call's plain-text answer, plus token usage."""
    answer: str
    input_tokens: int
    output_tokens: int


@dataclass
class InsightCitation:
    """One grounded field/value the LLM cited as evidence for its claim — re-verified against real data before trust."""
    source: str
    field: str
    value: str


@dataclass
class InsightComputation:
    """
    A claimed calculation, restricted to a small fixed set of generically-
    verifiable operations (see app/services/insight_verification.py) —
    never a free-form expression, so Python can safely re-run it without
    evaluating arbitrary LLM-generated code. `operands` must be the exact
    same string values as some of the claim's citations — grounding the
    computation the same way citations ground the claim itself.
    """
    operation: str
    operands: list[str]
    result: float


@dataclass
class InsightDraft:
    """
    An LLM's structured, cited finding — "draft" because nothing here is
    trusted yet. Only becomes a real Insight after independent Python
    verification (see app/services/insight_verification.py) confirms every
    citation matches real data and any computation checks out.
    """
    claim: str
    severity: str
    citations: list[InsightCitation]
    computation: InsightComputation | None
    input_tokens: int
    output_tokens: int


@dataclass
class ExtractionResult:
    """One document's extraction: every field's value/confidence, plus the call's token usage.

    cache_read_input_tokens > 0 means part of this call's input (typically
    the document/text content block) was served from Anthropic's prompt
    cache instead of being reprocessed — the concrete, provable signal that
    caching repeated test-extraction calls against the same document is
    actually saving tokens, not just configured.
    """
    fields: dict[str, FieldExtractionResult]
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


class LLMProvider(Protocol):
    """
    Protocol for an LLM provider configured with one tenant's BYOK
    credentials + chosen model (see TenantLLMConfig).

    Concrete implementations (e.g. AnthropicLLMProvider, OpenAILLMProvider)
    are added once a real API key is available to test against — this
    Protocol only fixes the interface extraction code depends on, so adding
    a new provider never requires touching the extraction endpoint.
    """

    async def extract_fields(
        self,
        document_content: bytes,
        content_type: str,
        system_prompt: str,
        field_definitions: list[dict[str, Any]],
    ) -> ExtractionResult:
        """
        Extract every requested field's value from a document in one call
        (never one call per field — token cost matters).

        Args:
            document_content: Raw document bytes (e.g. a PDF).
            content_type: MIME type of the document.
            system_prompt: Combined system + tenant extraction_prompt.
            field_definitions: [{"field_name": ..., "field_type": ..., "is_required": ..., "extraction_prompt": ...}, ...]

        Returns:
            ExtractionResult with one FieldExtractionResult per requested field, plus token usage.
        """
        ...

    async def answer_prompt(
        self, system_prompt: str, user_prompt: str, max_output_tokens: int | None = None
    ) -> ReasoningResult:
        """
        Free-form reasoning call: given a system prompt and a fully-assembled
        user prompt (the caller embeds any context/data directly as text —
        no document, no forced schema), return the model's plain-text answer
        plus token usage.

        Used to test a Relationship.reasoning_prompt against real resolved
        data before Section 4's full verified Insight pipeline exists (see
        TASKS.md) — deliberately unstructured, no forced citations here.
        Also used by /ask (app/api/ask.py) with max_output_tokens set from
        the tenant's TenantLLMConfig.max_output_tokens, reusing the same
        cap that already governs generate_insight rather than adding a
        second setting.
        """
        ...

    async def generate_insight(self, system_prompt: str, user_prompt: str) -> InsightDraft:
        """
        Structured reasoning call for the real Insight pipeline: forces
        JSON output with a claim, a severity, grounded citations
        (source/field/value), and an optional computation restricted to a
        small fixed set of operations — never free text, never an
        arbitrary expression. This is what makes independent Python
        verification possible before anything is persisted (see
        app/services/insight_verification.py).
        """
        ...

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """
        Embed a batch of plain-text strings for /ask's semantic retrieval
        (app/services/embedding.py, app/services/retrieval.py). Returns one
        vector per input text, same order.

        Only OllamaLLMProvider implements this for real, via Ollama's
        native /api/embeddings endpoint — Anthropic has no embeddings API,
        so AnthropicLLMProvider.embed raises LLMProviderError. Callers
        (app/api/ask.py) check the tenant's provider up front and return a
        clean 4xx rather than let that surface as a raw exception.
        """
        ...
