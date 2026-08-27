"""
Field extraction. Uses a real LLMProvider (app/llm/) when the tenant has a
BYOK TenantLLMConfig and the instance has a document we can extract text
from or send natively (see app/services/documents.py); falls back to a
canned response otherwise (no config yet, or an unsupported file type) so
Applications keep working before an LLM key is set.
"""
from dataclasses import dataclass

from sqlalchemy import delete, select

from app.db import AsyncSession
from app.llm import get_llm_provider
from app.llm.pricing import estimate_cost_usd
from app.models import Application, ApplicationDocument, ExtractedField, FieldDefinition, LLMUsageRecord, TenantLLMConfig
from app.services.documents import prepare_document_for_llm
from app.storage import get_storage

_CANNED_VALUES_BY_TYPE = {
    "string": "Sample Value",
    "number": "12345",
    "date": "2026-01-01",
}

_BASE_SYSTEM_PROMPT = (
    "You extract structured field values from documents (contracts, purchase "
    "orders, invoices, and similar business records). Use only what's actually "
    "in the document — never guess or fabricate a value. Give an honest "
    "confidence score (0-1) reflecting how certain you are the value is correct."
)

_SUPPORTED_LLM_CONTENT_TYPES = {"application/pdf", "text/plain"}


def _canned_value_for_type(field_type: str) -> str:
    """Fake value for extraction step 1 — proves the pipeline shape without reading the document."""
    return _CANNED_VALUES_BY_TYPE.get(field_type, "N/A")


@dataclass
class ExtractedFieldResult:
    field_name: str
    field_type: str
    value: str
    confidence: float


@dataclass
class ExtractionRunResult:
    """What run_extraction produces: the field results, plus usage — usage is
    None when the canned fallback ran (no real LLM call was made)."""
    fields: list[ExtractedFieldResult]
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None


def _run_canned_extraction(field_definitions: list[FieldDefinition]) -> list[ExtractedFieldResult]:
    return [
        ExtractedFieldResult(
            field_name=fd.field_name,
            field_type=fd.field_type,
            value=_canned_value_for_type(fd.field_type),
            confidence=0.5,
        )
        for fd in field_definitions
    ]


async def _run_real_extraction(
    llm_config: TenantLLMConfig,
    application: Application,
    processed_content: bytes,
    effective_content_type: str,
    field_definitions: list[FieldDefinition],
):
    """Returns (results, ExtractionResult) — the latter carries token/cache usage."""
    provider = get_llm_provider(llm_config)

    system_prompt = _BASE_SYSTEM_PROMPT
    if application.extraction_prompt:
        system_prompt += f"\n\nAdditional guidance for this document type:\n{application.extraction_prompt}"

    field_dicts = [
        {
            "field_name": fd.field_name,
            "field_type": fd.field_type,
            "is_required": fd.is_required,
            "extraction_prompt": fd.extraction_prompt,
        }
        for fd in field_definitions
    ]

    extraction = await provider.extract_fields(
        processed_content, effective_content_type, system_prompt, field_dicts
    )

    results = []
    for fd in field_definitions:
        field_result = extraction.fields.get(fd.field_name)
        results.append(
            ExtractedFieldResult(
                field_name=fd.field_name,
                field_type=fd.field_type,
                value=field_result.value if field_result else "N/A",
                confidence=field_result.confidence if field_result else 0.0,
            )
        )

    return results, extraction


async def run_extraction(
    session: AsyncSession,
    tenant_id: int,
    application_id: int,
    instance_id: int,
    persist_fields: bool = True,
    purpose: str = "extraction",
) -> ExtractionRunResult:
    """
    Extract values for every FieldDefinition on an Application and return
    the results plus token usage. Also persists an LLMUsageRecord when a
    real LLM call was made — a real call costs real money regardless of
    persist_fields, so usage/cost is always tracked.

    persist_fields=True (default): writes ExtractedField rows for the given
    instance, replacing any prior run's values — the real, governed path.
    persist_fields=False: results are computed and returned but never
    written to ExtractedField — used by prompt testing (app/api/applications.py's
    test_extraction), where the whole point is to preview a value without it
    becoming real business data.
    """
    field_definitions = (
        await session.execute(
            select(FieldDefinition).where(
                FieldDefinition.application_id == application_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
    ).scalars().all()

    llm_config = (
        await session.execute(
            select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id)
        )
    ).scalar()
    document = (
        await session.execute(
            select(ApplicationDocument)
            .where(
                ApplicationDocument.application_instance_id == instance_id,
                ApplicationDocument.tenant_id == tenant_id,
            )
            .order_by(ApplicationDocument.uploaded_at.desc())
            .limit(1)
        )
    ).scalar()

    extraction = None
    effective_content_type = None
    processed_content = None

    if document is not None:
        storage = get_storage()
        raw_content = await storage.read(document.file_path)
        processed_content, effective_content_type = prepare_document_for_llm(
            raw_content, document.content_type or "", document.filename
        )

    if (
        llm_config is not None
        and processed_content is not None
        and effective_content_type in _SUPPORTED_LLM_CONTENT_TYPES
    ):
        application = (
            await session.execute(select(Application).where(Application.id == application_id))
        ).scalar()
        results, extraction = await _run_real_extraction(
            llm_config, application, processed_content, effective_content_type, field_definitions
        )
    else:
        results = _run_canned_extraction(field_definitions)

    if persist_fields:
        await session.execute(
            delete(ExtractedField).where(
                ExtractedField.application_instance_id == instance_id,
                ExtractedField.tenant_id == tenant_id,
            )
        )
        session.add_all(
            [
                ExtractedField(
                    tenant_id=tenant_id,
                    application_instance_id=instance_id,
                    field_name=r.field_name,
                    value=r.value,
                    confidence=r.confidence,
                )
                for r in results
            ]
        )

    run_result = ExtractionRunResult(fields=results)

    if extraction is not None and llm_config is not None:
        session.add(
            LLMUsageRecord(
                tenant_id=tenant_id,
                application_id=application_id,
                application_instance_id=instance_id,
                purpose=purpose,
                provider=llm_config.provider,
                model=llm_config.model,
                input_tokens=extraction.input_tokens,
                output_tokens=extraction.output_tokens,
                estimated_cost_usd=estimate_cost_usd(
                    llm_config.model, extraction.input_tokens, extraction.output_tokens
                ),
            )
        )
        run_result.input_tokens = extraction.input_tokens
        run_result.output_tokens = extraction.output_tokens
        run_result.cache_creation_input_tokens = extraction.cache_creation_input_tokens
        run_result.cache_read_input_tokens = extraction.cache_read_input_tokens

    await session.commit()

    return run_result
