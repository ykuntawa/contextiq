"""Cross-Application instance routes — the Workspace view (see CLAUDE.md: Workspace/Admin shell)."""
from datetime import datetime

from sqlalchemy import select

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import Application, ApplicationInstance

router = APIRouter(prefix="/instances", tags=["instances"])


class InstanceWithApplicationResponse(BaseModel):
    """An instance plus its Application's name — avoids a second lookup for a cross-Application list view."""
    id: int
    application_id: int
    application_name: str
    tenant_id: int
    state: str
    is_test: bool
    created_at: datetime
    updated_at: datetime


@router.get("", response_model=list[InstanceWithApplicationResponse])
async def list_all_instances(
    application_id: int | None = Query(None, description="Optional filter to one Application"),
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    List ApplicationInstances across every Application for the current
    tenant — the Workspace view, as opposed to GET /applications/{id}/instances
    which is scoped to one Application (the Admin config view).
    """
    query = (
        select(ApplicationInstance, Application.name)
        .join(Application, ApplicationInstance.application_id == Application.id)
        .where(ApplicationInstance.tenant_id == tenant_id)
        .order_by(ApplicationInstance.updated_at.desc())
    )
    if application_id is not None:
        query = query.where(ApplicationInstance.application_id == application_id)

    result = await session.execute(query)

    return [
        InstanceWithApplicationResponse(
            id=instance.id,
            application_id=instance.application_id,
            application_name=application_name,
            tenant_id=instance.tenant_id,
            state=instance.state,
            is_test=instance.is_test,
            created_at=instance.created_at,
            updated_at=instance.updated_at,
        )
        for instance, application_name in result.all()
    ]
