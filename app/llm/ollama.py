"""Ollama implementation of the LLMProvider Protocol — local, open-source, free (no API key)."""
import json
from typing import Any

import httpx

from app.llm.protocol import (
    ExtractionResult,
    FieldExtractionResult,
    InsightCitation,
    InsightComputation,
    InsightDraft,
    LLMProviderError,
    ReasoningResult,
)

_JSON_TYPE_BY_FIELD_TYPE = {
    "string": "string",
    "number": "number",
    "date": "string",
}

# Backstop, not the primary fix (see _build_insight_json_schema's maxItems
# comment for the actual root cause and its fix) — bounds worst-case
# latency/cost for any *other* way a local model might run long (e.g. a
# verbose "claim" string) that maxItems wouldn't catch. 2000 is 5-10x a
# real response's typical size (150-400 tokens observed live), generous
# enough to never truncate a legitimate answer. Tenant-overridable (see
# TenantLLMConfig.max_output_tokens) — this is only the fallback default
# when a tenant hasn't set one.
_DEFAULT_MAX_OUTPUT_TOKENS = 2000

# Tenant-overridable default for the citations array bound (see
# TenantLLMConfig.max_citations). Operands stays a hardcoded 2, never a
# setting — see that field's docstring for why.
_DEFAULT_MAX_CITATIONS = 6

# Hardcoded platform choice, not tenant-configurable — see
# DocumentChunk's docstring (app/models.py) for why. A tenant must pull
# this model separately from whatever chat model they've configured.
_EMBEDDING_MODEL = "nomic-embed-text"


def _build_insight_json_schema(max_citations: int) -> dict:
    """
    maxItems on citations/operands is a real fix for a real bug, not a
    defensive nicety: reproduced live, a local model (qwen2.5vl:7b) given
    this schema *without* a bound got stuck repeating the identical
    citation object and ran for 740s/~32,000 tokens before the httpx
    timeout cut it off, because grammar-constrained decoding only
    enforces what's *syntactically* valid at each step — an unbounded
    array never gives the decoder a structural reason to stop, so a model
    that starts repeating just keeps producing "valid" JSON forever.
    Re-running the identical prompt with these bounds added: 5.6s, 296
    tokens, a normal response (the model still tried to repeat once or
    twice near the cap, but was forced to close the array regardless).

    `max_citations` is the tenant-configurable half (see
    TenantLLMConfig.max_citations); operands stays fixed at 2 — the three
    operations this platform supports (see insight_verification.py) are
    all defined for exactly 2 operands, so it isn't a limit to tune, it's
    the arithmetic itself.
    """
    return {
        "type": "object",
        "properties": {
            "claim": {"type": "string"},
            "severity": {"type": "string", "enum": ["high", "medium", "low"]},
            "citations": {
                "type": "array",
                "maxItems": max_citations,
                "items": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string"},
                        "field": {"type": "string"},
                        "value": {"type": "string"},
                    },
                    "required": ["source", "field", "value"],
                },
            },
            "computation": {
                "type": "object",
                "properties": {
                    "operation": {
                        "type": "string",
                        "enum": ["elapsed_hours", "numeric_difference", "percentage_of", "none"],
                    },
                    "operands": {"type": "array", "maxItems": 2, "items": {"type": "string"}},
                    "result": {"type": "number"},
                },
                "required": ["operation", "operands", "result"],
            },
        },
        "required": ["claim", "severity", "citations", "computation"],
    }


def _build_json_schema(field_definitions: list[dict[str, Any]]) -> dict[str, Any]:
    """Same shape as AnthropicLLMProvider's tool schema, minus the tool-call wrapper."""
    properties: dict[str, Any] = {}
    for field in field_definitions:
        json_type = _JSON_TYPE_BY_FIELD_TYPE.get(field["field_type"], "string")
        properties[field["field_name"]] = {
            "type": "object",
            "properties": {
                "value": {"type": json_type},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["value", "confidence"],
        }

    return {
        "type": "object",
        "properties": properties,
        "required": [f["field_name"] for f in field_definitions],
    }


def _build_field_instructions(field_definitions: list[dict[str, Any]]) -> str:
    lines = ["Extract the following fields from the document below:"]
    for field in field_definitions:
        line = f"- {field['field_name']} ({field['field_type']})"
        if field.get("is_required"):
            line += " [required]"
        if field.get("extraction_prompt"):
            line += f": {field['extraction_prompt']}"
        lines.append(line)
    return "\n".join(lines)


class OllamaLLMProvider:
    """
    Implements LLMProvider against a local Ollama server — free, open-source,
    self-hosted, no API key (matches CLAUDE.md's open-source-by-default stack).

    Uses Ollama's JSON-schema-constrained output (the `format` field) rather
    than forced tool-calling — more reliable for smaller local models than
    tool-use, which they're often less consistent at than a hosted frontier model.

    Text only for now: scanned/image-only PDFs (application/pdf) aren't
    supported yet — Ollama's vision models take pre-rendered images, not raw
    PDF bytes the way Anthropic's API accepts, so that needs a PDF-to-image
    rendering step not yet built. Since the token-optimization work already
    prefers text extraction as the default path, this still covers the large
    majority of real documents (anything with a text layer).
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        max_output_tokens: int | None = None,
        max_citations: int | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        # Only generate_insight uses these — see TenantLLMConfig's docstring
        # for why extract_fields/answer_prompt keep their own fixed sizes.
        self.max_output_tokens = max_output_tokens or _DEFAULT_MAX_OUTPUT_TOKENS
        self.max_citations = max_citations or _DEFAULT_MAX_CITATIONS

    async def extract_fields(
        self,
        document_content: bytes,
        content_type: str,
        system_prompt: str,
        field_definitions: list[dict[str, Any]],
    ) -> ExtractionResult:
        if content_type != "text/plain":
            raise LLMProviderError(
                "OllamaLLMProvider only supports text/plain right now — scanned/image PDFs "
                "need a vision-capable provider (e.g. Anthropic) or PDF-to-image rendering, not yet built."
            )

        document_text = document_content.decode(errors="replace")
        schema = _build_json_schema(field_definitions)
        instructions = _build_field_instructions(field_definitions)

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": f"{instructions}\n\nDocument:\n{document_text}"},
                        ],
                        "format": schema,
                        "stream": False,
                        "options": {"num_predict": _DEFAULT_MAX_OUTPUT_TOKENS},
                    },
                )
                response.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMProviderError(f"Ollama call failed (is it running at {self.base_url}?): {e}") from e

        data = response.json()
        try:
            parsed = json.loads(data["message"]["content"])
        except (KeyError, ValueError) as e:
            raise LLMProviderError(f"Ollama returned unparseable output: {e}") from e

        fields = {
            field_name: FieldExtractionResult(
                value=str(result["value"]), confidence=float(result["confidence"])
            )
            for field_name, result in parsed.items()
        }

        return ExtractionResult(
            fields=fields,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )

    async def answer_prompt(
        self, system_prompt: str, user_prompt: str, max_output_tokens: int | None = None
    ) -> ReasoningResult:
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "stream": False,
                        "options": {"num_predict": max_output_tokens or _DEFAULT_MAX_OUTPUT_TOKENS},
                    },
                )
                response.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMProviderError(f"Ollama call failed (is it running at {self.base_url}?): {e}") from e

        data = response.json()
        return ReasoningResult(
            answer=data["message"]["content"],
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )

    async def generate_insight(self, system_prompt: str, user_prompt: str) -> InsightDraft:
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "format": _build_insight_json_schema(self.max_citations),
                        "stream": False,
                        "options": {"num_predict": self.max_output_tokens},
                    },
                )
                response.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMProviderError(f"Ollama call failed (is it running at {self.base_url}?): {e}") from e

        data = response.json()
        try:
            parsed = json.loads(data["message"]["content"])
        except (KeyError, ValueError) as e:
            raise LLMProviderError(f"Ollama returned unparseable output: {e}") from e

        citations = [
            InsightCitation(source=c["source"], field=c["field"], value=str(c["value"]))
            for c in parsed.get("citations", [])
        ]
        computation_data = parsed.get("computation") or {}
        computation = None
        if computation_data.get("operation") not in (None, "none"):
            computation = InsightComputation(
                operation=computation_data["operation"],
                operands=[str(o) for o in computation_data.get("operands", [])],
                result=float(computation_data.get("result", 0)),
            )

        return InsightDraft(
            claim=parsed["claim"],
            severity=parsed["severity"],
            citations=citations,
            computation=computation,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                for text in texts:
                    response = await client.post(
                        f"{self.base_url}/api/embeddings",
                        json={"model": _EMBEDDING_MODEL, "prompt": text},
                    )
                    response.raise_for_status()
                    vectors.append(response.json()["embedding"])
        except httpx.HTTPError as e:
            raise LLMProviderError(
                f"Ollama embedding call failed (is {_EMBEDDING_MODEL} pulled? "
                f"try `ollama pull {_EMBEDDING_MODEL}`): {e}"
            ) from e
        return vectors
