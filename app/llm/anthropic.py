"""Anthropic implementation of the LLMProvider Protocol."""
import base64
from typing import Any

import anthropic
from anthropic import AsyncAnthropic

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

_TOOL_NAME = "record_extracted_fields"
_INSIGHT_TOOL_NAME = "record_insight"

# Tenant-overridable defaults (see TenantLLMConfig.max_output_tokens/
# max_citations) — used only when a tenant hasn't set one. Anthropic's API
# requires max_tokens on every call regardless, so this was never the
# provider actually exposed to the runaway-cost bug (see ollama.py's
# _DEFAULT_MAX_OUTPUT_TOKENS comment) — kept here mainly for the same
# structural maxItems guard, and so the same tenant setting means the same
# thing across both providers.
_DEFAULT_MAX_OUTPUT_TOKENS = 1536
_DEFAULT_MAX_CITATIONS = 6


def _build_insight_schema(max_citations: int) -> dict:
    """
    maxItems bounds mirror app/llm/ollama.py's _build_insight_json_schema
    — see that module's comment for the real bug this prevents (a local
    model got stuck repeating the same citation forever under an
    unbounded array, reproduced and fixed live). Frontier hosted models
    are far less prone to this failure mode, and max_tokens already
    bounds worst-case cost here regardless, but there's no reason the
    same structural guard shouldn't apply to both providers. Operands
    stays fixed at 2 for the same reason as the Ollama schema — see
    TenantLLMConfig's docstring.
    """
    return {
        "type": "object",
        "properties": {
            "claim": {"type": "string", "description": "Plain-language statement of the finding."},
            "severity": {"type": "string", "enum": ["high", "medium", "low"]},
            "citations": {
                "type": "array",
                "maxItems": max_citations,
                "description": "Every field/value pair from the records you were given that grounds your claim. Never cite a value that wasn't actually shown to you.",
                "items": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string", "description": "Which record this came from, e.g. 'invoice', 'vendor_contract', 'incident'."},
                        "field": {"type": "string"},
                        "value": {"type": "string"},
                    },
                    "required": ["source", "field", "value"],
                },
            },
            "computation": {
                "type": "object",
                "description": "A calculation your claim depends on, if any. Use operation 'none' with empty operands and result 0 if there's nothing to calculate.",
                "properties": {
                    "operation": {
                        "type": "string",
                        "enum": ["elapsed_hours", "numeric_difference", "percentage_of", "none"],
                    },
                    "operands": {
                        "type": "array",
                        "maxItems": 2,
                        "items": {"type": "string"},
                        "description": "Must be the exact same string values as some of your citations.",
                    },
                    "result": {"type": "number"},
                },
                "required": ["operation", "operands", "result"],
            },
        },
        "required": ["claim", "severity", "citations", "computation"],
    }


def _build_input_schema(field_definitions: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Build a JSON schema, one property per field, so a single forced tool call
    returns every field's value + a self-assessed confidence in one shot —
    never one call per field.
    """
    properties: dict[str, Any] = {}
    for field in field_definitions:
        json_type = _JSON_TYPE_BY_FIELD_TYPE.get(field["field_type"], "string")
        properties[field["field_name"]] = {
            "type": "object",
            "properties": {
                "value": {"type": json_type},
                "confidence": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Your confidence that this value is correct, 0-1.",
                },
            },
            "required": ["value", "confidence"],
        }

    return {
        "type": "object",
        "properties": properties,
        "required": [f["field_name"] for f in field_definitions],
    }


def _build_field_instructions(field_definitions: list[dict[str, Any]]) -> str:
    lines = ["Extract the following fields from the attached document:"]
    for field in field_definitions:
        line = f"- {field['field_name']} ({field['field_type']})"
        if field.get("is_required"):
            line += " [required]"
        if field.get("extraction_prompt"):
            line += f": {field['extraction_prompt']}"
        lines.append(line)
    return "\n".join(lines)


class AnthropicLLMProvider:
    """Implements LLMProvider using the Anthropic Messages API — one call per document."""

    def __init__(
        self,
        api_key: str,
        model: str,
        max_output_tokens: int | None = None,
        max_citations: int | None = None,
    ):
        self.client = AsyncAnthropic(api_key=api_key)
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
        """
        content_type is always "application/pdf" or "text/plain" by the time
        it reaches here — app/services/documents.py has already picked the
        cheaper of the two wherever the document's content allows it.

        The document/text content block carries cache_control: repeated
        calls with the exact same block (e.g. re-testing a prompt against
        the same sample document) hit Anthropic's prompt cache instead of
        being reprocessed from scratch — see ExtractionResult.cache_read_input_tokens.
        """
        if content_type == "application/pdf":
            document_block: dict[str, Any] = {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": base64.b64encode(document_content).decode(),
                },
                "cache_control": {"type": "ephemeral"},
            }
        elif content_type == "text/plain":
            document_block = {
                "type": "text",
                "text": document_content.decode(errors="replace"),
                "cache_control": {"type": "ephemeral"},
            }
        else:
            raise ValueError(
                f"AnthropicLLMProvider only supports application/pdf or text/plain, got {content_type!r}"
            )

        schema = _build_input_schema(field_definitions)
        instructions = _build_field_instructions(field_definitions)

        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=system_prompt,
                messages=[
                    {
                        "role": "user",
                        "content": [document_block, {"type": "text", "text": instructions}],
                    }
                ],
                tools=[
                    {
                        "name": _TOOL_NAME,
                        "description": "Record the extracted value and confidence for every requested field.",
                        "input_schema": schema,
                    }
                ],
                tool_choice={"type": "tool", "name": _TOOL_NAME},
            )
        except anthropic.APIError as e:
            raise LLMProviderError(f"Anthropic API call failed: {e.message}") from e

        tool_use = next(block for block in response.content if block.type == "tool_use")

        fields = {
            field_name: FieldExtractionResult(
                value=str(result["value"]), confidence=float(result["confidence"])
            )
            for field_name, result in tool_use.input.items()
        }

        return ExtractionResult(
            fields=fields,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_creation_input_tokens=response.usage.cache_creation_input_tokens or 0,
            cache_read_input_tokens=response.usage.cache_read_input_tokens or 0,
        )

    async def answer_prompt(
        self, system_prompt: str, user_prompt: str, max_output_tokens: int | None = None
    ) -> ReasoningResult:
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=max_output_tokens or 1024,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except anthropic.APIError as e:
            raise LLMProviderError(f"Anthropic API call failed: {e.message}") from e

        text_block = next(block for block in response.content if block.type == "text")

        return ReasoningResult(
            answer=text_block.text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

    async def generate_insight(self, system_prompt: str, user_prompt: str) -> InsightDraft:
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=self.max_output_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
                tools=[
                    {
                        "name": _INSIGHT_TOOL_NAME,
                        "description": "Record a grounded finding with citations and, if applicable, the calculation behind it.",
                        "input_schema": _build_insight_schema(self.max_citations),
                    }
                ],
                tool_choice={"type": "tool", "name": _INSIGHT_TOOL_NAME},
            )
        except anthropic.APIError as e:
            raise LLMProviderError(f"Anthropic API call failed: {e.message}") from e

        tool_use = next(block for block in response.content if block.type == "tool_use")
        data = tool_use.input

        citations = [
            InsightCitation(source=c["source"], field=c["field"], value=str(c["value"]))
            for c in data.get("citations", [])
        ]
        computation_data = data.get("computation") or {}
        computation = None
        if computation_data.get("operation") not in (None, "none"):
            computation = InsightComputation(
                operation=computation_data["operation"],
                operands=[str(o) for o in computation_data.get("operands", [])],
                result=float(computation_data.get("result", 0)),
            )

        return InsightDraft(
            claim=data["claim"],
            severity=data["severity"],
            citations=citations,
            computation=computation,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise LLMProviderError(
            "Anthropic has no embeddings API — configure Ollama for this tenant to use /ask."
        )
