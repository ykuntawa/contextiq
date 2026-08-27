"""
Tenant-scoped semantic retrieval over DocumentChunk rows — the query half
of /ask's pipeline (app/services/embedding.py is the indexing half).

The confirmed_at relationship-traversal rule (see CLAUDE.md's non-negotiable
architecture rule) doesn't apply here: this never traverses a Relationship
between two ContextObjects, it only reads a tenant's own document-derived
chunks directly. tenant_id scoping is the only rule that applies, enforced
on every join below.
"""
from sqlalchemy import select

from app.db import AsyncSession
from app.models import ApplicationDocument, ApplicationInstance, ContextObject, DocumentChunk


async def retrieve_relevant_chunks(
    session: AsyncSession,
    tenant_id: int,
    query_embedding: list[float],
    context_object_id: int | None = None,
    application_instance_id: int | None = None,
    top_k: int = 5,
) -> list[tuple[DocumentChunk, float]]:
    """
    Cosine-distance nearest-neighbor search, closest first. At most one of
    context_object_id/application_instance_id is expected to be set by
    callers (app/api/ask.py enforces this) — neither set means "search
    every embedded document for this tenant" (the top-level Ask page's
    default), narrower scoping is an explicit opt-in.

    context_object_id only makes sense for an Application-backed Context
    Object (source_type == "application") — a connector-backed one has no
    documents at all, so it returns [] immediately, same asymmetry as
    _data_changed_at() in app/workers/worker.py.
    """
    distance = DocumentChunk.embedding.cosine_distance(query_embedding).label("distance")
    query = (
        select(DocumentChunk, distance)
        .join(ApplicationDocument, ApplicationDocument.id == DocumentChunk.application_document_id)
        .where(DocumentChunk.tenant_id == tenant_id, ApplicationDocument.tenant_id == tenant_id)
    )

    if application_instance_id is not None:
        query = query.where(ApplicationDocument.application_instance_id == application_instance_id)
    elif context_object_id is not None:
        context_object = (
            await session.execute(
                select(ContextObject).where(
                    ContextObject.id == context_object_id,
                    ContextObject.tenant_id == tenant_id,
                )
            )
        ).scalar()
        if context_object is None or context_object.source_type != "application":
            return []
        query = (
            query.join(ApplicationInstance, ApplicationInstance.id == ApplicationDocument.application_instance_id)
            .where(
                ApplicationInstance.application_id == context_object.source_id,
                ApplicationInstance.tenant_id == tenant_id,
            )
        )
    # else: neither scope given — the base query above is already
    # tenant_id-scoped on both tables, so this falls through to a genuine
    # tenant-wide search with no further narrowing.

    query = query.order_by(distance).limit(top_k)
    return [(row[0], row[1]) for row in (await session.execute(query)).all()]
