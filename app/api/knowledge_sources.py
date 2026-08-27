"""
Tenant-wide view of every uploaded document and how much of it is actually
searchable via /ask (app/api/ask.py) — backs both the knowledge-sources
browser page and the top-level Ask page's "by specific document" picker.
Read-only: uploading still goes through the existing per-instance endpoint
(POST /applications/{id}/instances/{id}/documents) — no new upload path.
"""
from datetime import datetime

from sqlalchemy import func, select

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import Application, ApplicationDocument, ApplicationInstance, DocumentChunk

router = APIRouter(prefix="/application-documents", tags=["knowledge-sources"])


class ApplicationDocumentWithChunkCount(BaseModel):
    id: int
    filename: str
    content_type: str | None
    uploaded_at: datetime
    application_id: int
    application_name: str
    application_instance_id: int
    chunk_count: int


@router.get("", response_model=list[ApplicationDocumentWithChunkCount])
async def list_application_documents(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Every document uploaded for this tenant, across every Application/instance, newest first."""
    chunk_counts = (
        select(
            DocumentChunk.application_document_id,
            func.count(DocumentChunk.id).label("chunk_count"),
        )
        .where(DocumentChunk.tenant_id == tenant_id)
        .group_by(DocumentChunk.application_document_id)
        .subquery()
    )

    result = await session.execute(
        select(
            ApplicationDocument,
            Application.id,
            Application.name,
            func.coalesce(chunk_counts.c.chunk_count, 0),
        )
        .join(ApplicationInstance, ApplicationInstance.id == ApplicationDocument.application_instance_id)
        .join(Application, Application.id == ApplicationInstance.application_id)
        .outerjoin(chunk_counts, chunk_counts.c.application_document_id == ApplicationDocument.id)
        .where(ApplicationDocument.tenant_id == tenant_id)
        .order_by(ApplicationDocument.uploaded_at.desc())
    )

    return [
        ApplicationDocumentWithChunkCount(
            id=document.id,
            filename=document.filename,
            content_type=document.content_type,
            uploaded_at=document.uploaded_at,
            application_id=application_id,
            application_name=application_name,
            application_instance_id=document.application_instance_id,
            chunk_count=chunk_count,
        )
        for document, application_id, application_name, chunk_count in result.all()
    ]
