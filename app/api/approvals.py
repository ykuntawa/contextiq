"""
Cross-Application approvals — the queue view (see CLAUDE.md: Workspace/
Admin shell). Approve/Reject actions themselves already exist per-instance
(POST /applications/{id}/instances/{id}/approve, same file as
resolve_pending_transition); this is the missing piece — a single list of
everything currently awaiting *someone's* approval across every Application,
so a reviewer doesn't have to already be on the right instance's page to
find it. Mirrors app/api/instances.py's cross-Application listing shape.
"""
from datetime import datetime

from sqlalchemy import select

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import Application, ApplicationInstance
from app.services.instance_transitions import has_blocking_insight, resolve_pending_transition

router = APIRouter(prefix="/approvals", tags=["approvals"])


class PendingApprovalResponse(BaseModel):
    """One instance currently sitting at a transition that requires approval."""
    application_id: int
    application_name: str
    instance_id: int
    state: str
    to_state: str
    approver_role: str
    is_blocked: bool
    updated_at: datetime


@router.get("/pending", response_model=list[PendingApprovalResponse])
async def list_pending_approvals(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Every real (non-test) instance, across every Application, currently
    awaiting approval — newest-updated first. Visible to any authenticated
    user regardless of role (same transparency convention as GET /insights);
    the frontend gates the actual Approve/Reject *action* to
    current_user.role == approver_role, same as the per-instance page
    already does. Includes `is_blocked` (a high-severity open Insight on
    the instance) so the dashboard can show why an otherwise-approvable
    item can't be acted on yet, rather than just omitting it.
    """
    result = await session.execute(
        select(ApplicationInstance, Application.name)
        .join(Application, ApplicationInstance.application_id == Application.id)
        .where(
            ApplicationInstance.tenant_id == tenant_id,
            ApplicationInstance.is_test.is_(False),
        )
        .order_by(ApplicationInstance.updated_at.desc())
    )
    rows = result.all()

    pending: list[PendingApprovalResponse] = []
    for instance, application_name in rows:
        rule = await resolve_pending_transition(session, instance.application_id, instance, tenant_id)
        if rule is None or not rule.requires_approval:
            continue
        is_blocked = await has_blocking_insight(session, instance.application_id, instance.id, tenant_id)
        pending.append(
            PendingApprovalResponse(
                application_id=instance.application_id,
                application_name=application_name,
                instance_id=instance.id,
                state=instance.state,
                to_state=rule.to_state,
                approver_role=rule.approver_role,
                is_blocked=is_blocked,
                updated_at=instance.updated_at,
            )
        )
    return pending
