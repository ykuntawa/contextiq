"""
Free-form Q&A grounded in real uploaded document text (contracts, invoices,
POs), via retrieval over DocumentChunk (app/services/embedding.py builds
the index, app/services/retrieval.py queries it).

Deliberately NOT part of the Insight-verification trust story (see
app/services/insight_verification.py, CLAUDE.md's Insight section): an
Insight's citations are independently re-verified against real structured
field values; /ask's citations are the real excerpts the model was shown,
but the model's free-text answer itself is never re-checked the same way.
AskResponse.warning states this plainly rather than letting the UI imply a
stronger guarantee than what's actually true.
"""
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, model_validator

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.llm import get_llm_provider
from app.llm.pricing import estimate_cost_usd
from app.models import ApplicationDocument, ApplicationInstance, ContextObject, LLMUsageRecord, TenantLLMConfig
from app.services.retrieval import retrieve_relevant_chunks

router = APIRouter(prefix="/ask", tags=["ask"])

_NOT_GROUNDED_WARNING = (
    "This answer is grounded in retrieved document excerpts, but — unlike "
    "an Insight — these citations are not independently re-verified against "
    "structured field values."
)


class AskRequest(BaseModel):
    question: str
    context_object_id: int | None = None
    application_instance_id: int | None = None
    top_k: int = 5

    @model_validator(mode="after")
    def _at_most_one_scope(self):
        if self.context_object_id is not None and self.application_instance_id is not None:
            raise ValueError(
                "Set at most one of context_object_id or application_instance_id — "
                "leave both unset to search every embedded document for this tenant."
            )
        return self


class AskCitation(BaseModel):
    application_document_id: int
    filename: str
    chunk_index: int
    excerpt: str


class AskResponse(BaseModel):
    answer: str
    citations: list[AskCitation]
    warning: str = _NOT_GROUNDED_WARNING


_SYSTEM_PROMPT = (
    "Answer the question using only the document excerpts provided below. "
    "If the excerpts don't contain enough information to answer, say so "
    "plainly rather than guessing or using outside knowledge."
)


def _build_user_prompt(question: str, chunks_with_filenames: list[tuple[str, int, str]]) -> str:
    excerpt_blocks = [
        f"[Document: {filename}, excerpt {chunk_index}]\n{text}"
        for filename, chunk_index, text in chunks_with_filenames
    ]
    return f"Excerpts:\n\n{'\n\n'.join(excerpt_blocks)}\n\nQuestion: {question}"


@router.post("", response_model=AskResponse)
async def ask(
    request: AskRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    llm_config = (
        await session.execute(select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id))
    ).scalar()
    if llm_config is None or llm_config.provider != "ollama":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Configure Ollama for this tenant to use /ask — Anthropic has no embeddings API.",
        )

    if request.application_instance_id is not None:
        instance = (
            await session.execute(
                select(ApplicationInstance).where(
                    ApplicationInstance.id == request.application_instance_id,
                    ApplicationInstance.tenant_id == tenant_id,
                )
            )
        ).scalar()
        if instance is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application instance not found")
    elif request.context_object_id is not None:
        context_object = (
            await session.execute(
                select(ContextObject).where(
                    ContextObject.id == request.context_object_id,
                    ContextObject.tenant_id == tenant_id,
                )
            )
        ).scalar()
        if context_object is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context Object not found")
    # else: no scope given — searches every embedded document for this
    # tenant, nothing to validate up front.

    provider = get_llm_provider(llm_config)
    [query_embedding] = await provider.embed([request.question])

    results = await retrieve_relevant_chunks(
        session,
        tenant_id,
        query_embedding,
        context_object_id=request.context_object_id,
        application_instance_id=request.application_instance_id,
        top_k=request.top_k,
    )

    if not results:
        return AskResponse(
            answer="No relevant document content found yet — nothing embedded for this scope.",
            citations=[],
        )

    document_ids = [chunk.application_document_id for chunk, _ in results]
    documents = (
        await session.execute(select(ApplicationDocument).where(ApplicationDocument.id.in_(document_ids)))
    ).scalars().all()
    filename_by_document_id = {d.id: d.filename for d in documents}

    chunks_with_filenames = [
        (filename_by_document_id.get(chunk.application_document_id, "unknown"), chunk.chunk_index, chunk.text)
        for chunk, _ in results
    ]
    user_prompt = _build_user_prompt(request.question, chunks_with_filenames)

    result = await provider.answer_prompt(_SYSTEM_PROMPT, user_prompt, max_output_tokens=llm_config.max_output_tokens)

    session.add(
        LLMUsageRecord(
            tenant_id=tenant_id,
            application_id=None,
            application_instance_id=request.application_instance_id,
            purpose="ask",
            provider=llm_config.provider,
            model=llm_config.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            estimated_cost_usd=estimate_cost_usd(llm_config.model, result.input_tokens, result.output_tokens),
        )
    )
    await session.commit()

    citations = [
        AskCitation(
            application_document_id=chunk.application_document_id,
            filename=filename_by_document_id.get(chunk.application_document_id, "unknown"),
            chunk_index=chunk.chunk_index,
            excerpt=chunk.text,
        )
        for chunk, _ in results
    ]

    return AskResponse(answer=result.answer, citations=citations)
