"""
Admin-facing routes for the scheduled reasoning job (see
app/workers/worker.py): view/edit the per-tenant schedule, browse recent
execution history, and trigger an immediate manual run — the visible
counterpart to a job that otherwise only wrote to server logs.
"""
from datetime import datetime

from arq import ArqRedis
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import ReasoningJobRun, TenantReasoningSchedule
from app.queue import get_arq_pool
from app.services.reasoning_schedule import get_or_default_schedule
from app.workers.worker import estimate_reasoning_sweep

router = APIRouter(prefix="/reasoning-job", tags=["reasoning-job"])


class ReasoningScheduleUpdate(BaseModel):
    enabled: bool
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)


class ReasoningScheduleResponse(BaseModel):
    tenant_id: int
    enabled: bool
    hour: int
    minute: int

    class Config:
        from_attributes = True


class ReasoningJobRunResponse(BaseModel):
    id: int
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    candidates_checked: int
    insights_created: int
    insights_rejected: int
    status: str
    error_summary: str | None

    class Config:
        from_attributes = True


class ReasoningJobRunDetailResponse(ReasoningJobRunResponse):
    """Same fields as the list view, plus the full step-by-step log — kept out of the list response since it can grow with the sweep, not needed until a details view is actually opened."""
    log: list[dict]


class ReasoningSweepEstimateResponse(BaseModel):
    pending_checks: int
    estimated_input_tokens: int
    max_output_tokens_per_check: int | None
    typical_output_tokens_per_check: int | None

    class Config:
        from_attributes = True


@router.get("/schedule", response_model=ReasoningScheduleResponse)
async def get_schedule(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Current schedule, or the unpersisted default (enabled, 02:00 UTC) if never configured."""
    return await get_or_default_schedule(session, tenant_id)


@router.put("/schedule", response_model=ReasoningScheduleResponse)
async def set_schedule(
    request: ReasoningScheduleUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Create or update the tenant's schedule row. hour/minute are UTC (see
    TenantReasoningSchedule docstring) — the scheduled job checks these
    against the current UTC time on its own 15-minute tick, so a saved
    time takes effect on the next tick that falls in the same bucket, not
    instantly.
    """
    schedule = (
        await session.execute(
            select(TenantReasoningSchedule).where(TenantReasoningSchedule.tenant_id == tenant_id)
        )
    ).scalar()
    if schedule is None:
        schedule = TenantReasoningSchedule(tenant_id=tenant_id)
        session.add(schedule)

    schedule.enabled = request.enabled
    schedule.hour = request.hour
    schedule.minute = request.minute

    await session.commit()
    await session.refresh(schedule)
    return schedule


@router.get("/runs", response_model=list[ReasoningJobRunResponse])
async def list_job_runs(
    limit: int = 20,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Recent execution history for this tenant, newest first — both scheduled and manual runs."""
    result = await session.execute(
        select(ReasoningJobRun)
        .where(ReasoningJobRun.tenant_id == tenant_id)
        .order_by(ReasoningJobRun.started_at.desc())
        .limit(min(limit, 100))
    )
    return result.scalars().all()


@router.get("/runs/{run_id}", response_model=ReasoningJobRunDetailResponse)
async def get_job_run(
    run_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Full detail for one run, including its step-by-step log — the Admin UI's details view."""
    run = (
        await session.execute(
            select(ReasoningJobRun).where(
                ReasoningJobRun.id == run_id, ReasoningJobRun.tenant_id == tenant_id
            )
        )
    ).scalar()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run


@router.get("/estimate", response_model=ReasoningSweepEstimateResponse)
async def get_sweep_estimate(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    A preview of what triggering the sweep right now would cost — how
    many checks are actually pending (same dedup gates a real sweep
    uses), an estimated total input size, and the worst-case output
    ceiling per check for this tenant's configured provider. Computed
    without calling an LLM at all (see estimate_reasoning_sweep) — shown
    on the Admin page before "Run now" so the cost isn't a surprise.
    """
    estimate = await estimate_reasoning_sweep(session, tenant_id)
    return estimate


@router.post("/run-now", status_code=202)
async def run_now(
    tenant_id: int = Depends(get_tenant_id),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Enqueues an immediate sweep for this tenant (app/workers/worker.py's
    run_reasoning_now_job), ignoring the configured schedule/enabled flag
    entirely — same manual-override relationship the rest of this
    platform already has everywhere else (e.g. /advance vs. auto-advance).
    Returns immediately; the result shows up as a new row in GET .../runs
    once the worker picks the job up, not in this response.
    """
    await arq_pool.enqueue_job("run_reasoning_now_job", tenant_id)
    return {"status": "enqueued"}
