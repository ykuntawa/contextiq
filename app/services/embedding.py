"""
Chunk + embed one ApplicationDocument's plain-text content into
DocumentChunk rows — the indexing half of /ask's retrieval pipeline (see
app/services/retrieval.py for the query half).

Best-effort background work, same tolerance as extraction's "no LLM config
yet" fallback: a missing/non-Ollama TenantLLMConfig or an unextractable
document (scanned PDF, no text layer) logs and returns 0 rather than
raising — embedding a document is never required for the rest of the
platform to keep working.
"""
import logging

from sqlalchemy import delete, select

from app.db import AsyncSession
from app.llm import get_llm_provider
from app.llm.protocol import LLMProviderError
from app.models import ApplicationDocument, DocumentChunk, TenantLLMConfig
from app.services.chunking import chunk_text
from app.services.documents import prepare_document_for_llm
from app.storage import get_storage

logger = logging.getLogger("contextiq.embedding")


async def embed_application_document(
    session: AsyncSession, tenant_id: int, application_document_id: int
) -> int:
    """
    Chunks + embeds one document, replacing any existing DocumentChunk rows
    for it (delete-then-insert, so re-running after a re-upload never
    leaves stale chunks behind). Returns the number of chunks written.
    """
    document = (
        await session.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.id == application_document_id,
                ApplicationDocument.tenant_id == tenant_id,
            )
        )
    ).scalar()
    if document is None:
        logger.warning(
            "embed_application_document: document=%s not found for tenant=%s",
            application_document_id,
            tenant_id,
        )
        return 0

    llm_config = (
        await session.execute(
            select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id)
        )
    ).scalar()
    if llm_config is None or llm_config.provider != "ollama":
        logger.info(
            "embed_application_document: document=%s skipped — /ask requires an "
            "Ollama-configured tenant (embeddings aren't available for provider=%s)",
            application_document_id,
            llm_config.provider if llm_config else None,
        )
        return 0

    storage = get_storage()
    raw_content = await storage.read(document.file_path)
    processed_content, effective_content_type = prepare_document_for_llm(
        raw_content, document.content_type or "", document.filename
    )

    if effective_content_type != "text/plain":
        logger.info(
            "embed_application_document: document=%s skipped — no extractable "
            "text (scanned/image-only PDF, no OCR in v1)",
            application_document_id,
        )
        return 0

    text = processed_content.decode(errors="replace")
    chunks = chunk_text(text)
    if not chunks:
        logger.info("embed_application_document: document=%s produced no chunks (empty document)", application_document_id)
        return 0

    provider = get_llm_provider(llm_config)
    try:
        vectors = await provider.embed(chunks)
    except LLMProviderError as e:
        logger.warning("embed_application_document: document=%s embedding failed: %s", application_document_id, e)
        return 0

    await session.execute(
        delete(DocumentChunk).where(
            DocumentChunk.tenant_id == tenant_id,
            DocumentChunk.application_document_id == application_document_id,
        )
    )
    session.add_all(
        [
            DocumentChunk(
                tenant_id=tenant_id,
                application_document_id=application_document_id,
                chunk_index=i,
                text=chunk,
                embedding=vector,
            )
            for i, (chunk, vector) in enumerate(zip(chunks, vectors))
        ]
    )
    await session.commit()

    return len(chunks)
