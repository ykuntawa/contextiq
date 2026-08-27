"""
Shared lookup for TenantReasoningSchedule — used by both the scheduled
reasoning job (app/workers/worker.py, to decide whether a sweep is due)
and the Admin API (app/api/reasoning_jobs.py, to render/edit current
settings), so "what does this tenant's schedule actually say" has exactly
one implementation.
"""
from sqlalchemy import select

from app.db import AsyncSession
from app.models import TenantReasoningSchedule


async def get_or_default_schedule(session: AsyncSession, tenant_id: int) -> TenantReasoningSchedule:
    """
    The tenant's TenantReasoningSchedule row, or an unpersisted default
    (enabled, 02:00 UTC) if none exists yet — same permissive-when-
    unconfigured convention used elsewhere (see the model's docstring), so
    a tenant that's never opened the Admin settings for this still gets a
    working nightly sweep, and the GET endpoint has something real to show
    instead of a 404.

    The default's enabled/hour/minute are passed explicitly rather than
    relying on the Column's own `default=` — those only apply at flush
    time, so an unpersisted, never-committed instance would otherwise come
    back with every field None (caught live: the API's response model
    correctly rejected exactly that shape rather than silently returning
    nulls).
    """
    schedule = (
        await session.execute(
            select(TenantReasoningSchedule).where(TenantReasoningSchedule.tenant_id == tenant_id)
        )
    ).scalar()
    if schedule is not None:
        return schedule
    return TenantReasoningSchedule(tenant_id=tenant_id, enabled=True, hour=2, minute=0)
