"""Insight routes — what the product surfaces to end users (see CLAUDE.md: always "Insight," never "Finding"/"Alert")."""
from datetime import datetime

from arq import ArqRedis
from sqlalchemy import select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, model_validator

from app.auth import CurrentUser, get_current_user, get_tenant_id, require_admin
from app.db import AsyncSession, get_session
from app.models import ContextObject, Insight, Notification, Relationship
from app.queue import get_arq_pool
from app.services.context_objects import (
    assemble_context,
    get_context_object_attribute_descriptions,
    get_related_context_objects,
    get_source_record_for_context_object,
    match_citation_source,
)
from app.services.instance_transitions import get_matching_insight_resolution_triggers
from app.services.stakeholder_routing import get_authorized_roles, route_stakeholders

router = APIRouter(prefix="/insights", tags=["insights"])

_VALID_STATUSES = {"open", "resolved", "disputed", "superseded"}
# "superseded" is never set through this API — only the reasoning pipeline
# sets it (see app/services/reasoning.py's _supersede_stale_open_insight),
# when a fresh, verified check replaces an open Insight whose source data
# has since changed. Included here only so status_filter can query for it;
# resolve_insight below still only ever accepts resolved/disputed.
# Only high-severity Insights gate Resolve/Dispute by role — the same
# threshold that blocks instance advancement and triggers routing (see
# has_blocking_insight/route_stakeholders). Medium/Low stay open to any
# authenticated user: nobody was routed to them, so there's no "owning
# role" to enforce.
_GATED_SEVERITY = "high"


class NotificationResponse(BaseModel):
    """
    A stakeholder-routing record. `channel`/`sent` are always `"stub"`/
    `False` right now — see Notification model docstring: the real
    Slack/email send is deliberately not implemented yet. `identity_field_id`
    is null for a role-owner routed Notification (see Notification model
    docstring's two routing paths) — non-null only means "named-in-the-data
    person" routing produced this row.

    Defined ahead of InsightResponse (not where it's first used below) so
    escalate_insight's `response_model=list[NotificationResponse]` can
    reference it — Python resolves that at decoration time, top to bottom.
    """
    id: int
    insight_id: int
    identity_field_id: int | None
    role_label: str
    raw_value: str
    recipient_name: str | None
    recipient_email: str | None
    matched_directory: bool
    channel: str
    sent: bool
    created_at: datetime

    class Config:
        from_attributes = True


class InsightResponse(BaseModel):
    """
    Matches the Admin mockup's insight card: severity bar + plain-language
    claim + citation line. `citations`/`computation` are the *verified*
    structures persisted by app/services/insight_verification.py, not the
    LLM's raw (possibly wrong) claim.

    `authorized_roles` is the set of User.role values allowed to resolve/
    dispute this Insight (see get_authorized_roles) — only *enforced* for
    high-severity Insights (see resolve_insight), but returned for every
    Insight so the frontend can render it consistently. An empty list
    means nothing's configured to gate against, i.e. open to anyone.
    """
    id: int
    tenant_id: int
    context_object_id: int
    relationship_id: int | None
    source_record_id: str
    insight_type: str
    claim: str
    severity: str
    citations: list[dict]
    computation: dict | None
    status: str
    created_at: datetime
    authorized_roles: list[str]

    class Config:
        from_attributes = True


async def to_insight_response(session: AsyncSession, tenant_id: int, insight: Insight) -> InsightResponse:
    authorized_roles = await get_authorized_roles(session, tenant_id, insight)
    return InsightResponse(
        id=insight.id,
        tenant_id=insight.tenant_id,
        context_object_id=insight.context_object_id,
        relationship_id=insight.relationship_id,
        source_record_id=insight.source_record_id,
        insight_type=insight.insight_type,
        claim=insight.claim,
        severity=insight.severity,
        citations=insight.citations,
        computation=insight.computation,
        status=insight.status,
        created_at=insight.created_at,
        authorized_roles=sorted(authorized_roles),
    )


@router.get("", response_model=list[InsightResponse])
async def list_insights(
    status_filter: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Every Insight for the tenant, newest first — the Workspace Insights
    view points here instead of a hardcoded list (see CLAUDE.md's frontend
    reference). Optional `status_filter` (open/resolved/disputed).
    """
    query = select(Insight).where(Insight.tenant_id == tenant_id)
    if status_filter:
        if status_filter not in _VALID_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"status_filter must be one of {sorted(_VALID_STATUSES)}",
            )
        query = query.where(Insight.status == status_filter)
    query = query.order_by(Insight.created_at.desc())

    result = await session.execute(query)
    insights = result.scalars().all()
    return [await to_insight_response(session, tenant_id, i) for i in insights]


class InsightResolveRequest(BaseModel):
    """
    The mockup's per-insight action buttons ("Dispute line 3 rate",
    "Escalate to CFO", ...) are vertical-specific labels an admin authored
    for that demo, not something the platform should hardcode. This is the
    generic contract underneath any of them: every action either resolves
    the Insight (acknowledged, handled) or disputes it (contested, not
    accepted as correct) — which one a given UI button means is a frontend
    concern, not a backend one.
    """
    status: str = "resolved"

    @model_validator(mode="after")
    def _validate_status(self):
        if self.status not in ("resolved", "disputed"):
            raise ValueError("status must be 'resolved' or 'disputed'")
        return self


@router.patch("/{insight_id}/resolve", response_model=InsightResponse)
async def resolve_insight(
    insight_id: int,
    request: InsightResolveRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(get_current_user),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Mark an Insight resolved or disputed — the one state transition every
    mockup action ultimately reduces to.

    Role-gated for high-severity Insights only (see _GATED_SEVERITY): the
    caller's role must be among get_authorized_roles's result, unless
    that's empty (nothing configured to gate against — stays open).
    Medium/Low Insights are never gated, even if the same objects would
    otherwise imply an owning role, since nobody was routed to them and
    there's no blocking consequence riding on who acts. Admin does NOT get
    a blanket bypass here — same precedent as TransitionRule.approver_role
    not giving Admin an override on instance approvals; Admin's own lane
    is POST /{insight_id}/escalate instead, which re-notifies the
    authorized role(s) rather than acting on their behalf.

    Resolving (never disputing — see InsightResolutionTrigger model
    docstring) may also enqueue an auto-create job, e.g. a stakeholder
    confirming an "N seats unused" Insight generating a right-sizing
    purchase requisition — see create_insight_triggered_instance_job.
    """
    result = await session.execute(
        select(Insight).where(Insight.id == insight_id, Insight.tenant_id == tenant_id)
    )
    insight = result.scalar()
    if insight is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found")

    if insight.severity == _GATED_SEVERITY:
        authorized_roles = await get_authorized_roles(session, tenant_id, insight)
        if authorized_roles and current_user.role not in authorized_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only {sorted(authorized_roles)} can resolve or dispute this Insight",
            )

    insight.status = request.status
    await session.commit()
    await session.refresh(insight)

    if insight.status == "resolved":
        triggers = await get_matching_insight_resolution_triggers(session, insight.context_object_id, tenant_id)
        for trigger in triggers:
            await arq_pool.enqueue_job("create_insight_triggered_instance_job", trigger.id, insight.id, tenant_id)

    return await to_insight_response(session, tenant_id, insight)


@router.post("/{insight_id}/escalate", response_model=list[NotificationResponse])
async def escalate_insight(
    insight_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """
    Admin-only. Doesn't resolve or dispute anything — re-runs stakeholder
    routing (route_stakeholders) so whichever role(s) actually own this
    Insight's cited reference objects get a fresh Notification. This is
    Admin's own lane when a gated Insight sits unresolved, not a bypass of
    who's authorized to act on it (see resolve_insight's role gate) — same
    "Admin gets a separate action, not an override" precedent as Cancel
    alongside Approve/Reject on instance transitions.

    A no-op (returns []) for anything below high severity, same as the
    original routing call — route_stakeholders itself enforces that
    threshold, so there's nothing extra to check here.
    """
    result = await session.execute(
        select(Insight).where(Insight.id == insight_id, Insight.tenant_id == tenant_id)
    )
    insight = result.scalar()
    if insight is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found")

    source_result = await session.execute(
        select(ContextObject).where(
            ContextObject.id == insight.context_object_id, ContextObject.tenant_id == tenant_id
        )
    )
    source = source_result.scalar()
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This Insight's Context Object no longer exists"
        )

    instance_id = int(insight.source_record_id) if source.source_type == "application" else None
    record_id = insight.source_record_id if source.source_type == "connector" else None
    source_record = await get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    ) or {}
    additional_context = await assemble_context(session, source, source_record)

    return await route_stakeholders(session, tenant_id, insight, source.id, source_record, additional_context)


@router.get("/{insight_id}/notifications", response_model=list[NotificationResponse])
async def list_insight_notifications(
    insight_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Who was routed for this Insight (see app/services/stakeholder_routing.py) — only ever populated for high-severity Insights."""
    result = await session.execute(
        select(Insight).where(Insight.id == insight_id, Insight.tenant_id == tenant_id)
    )
    if result.scalar() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found")

    result = await session.execute(
        select(Notification).where(Notification.insight_id == insight_id, Notification.tenant_id == tenant_id)
    )
    return result.scalars().all()


class InsightCitationDetail(BaseModel):
    """One citation, enriched with the field's admin-authored description (ContextObjectAttribute) when one exists — same 'field (description): value' enrichment reasoning.py already weaves into the LLM prompt, surfaced back to the reviewer."""
    source: str
    field: str
    value: str
    description: str | None


class RelatedRecordGroup(BaseModel):
    """Every record of one Context Object type available for this Insight's drill-down — same shape assemble_context already produces, just given a response model."""
    context_object_name: str
    records: list[dict]


class InsightDetailResponse(BaseModel):
    """
    The drill-down view behind an Insight card: everything InsightResponse
    has, plus what a reviewer needs to see *exactly* where a claim came
    from — the rule that was checked (reasoning_prompt), field-level
    descriptions on each citation, and the full underlying records (not
    just the 1-2 fields that got cited), reconstructed live from current
    data via the same traversal/assembly the Insight was originally
    generated with.

    `computation`, when present, is the ONLY part of the claim
    independently re-verified by insight_verification.py — any further
    arithmetic in the claim text itself (e.g. multiplying a per-unit
    difference by a quantity) is the model's own narrative, not re-checked.
    The frontend should label this distinction explicitly rather than
    imply the whole claim was verified end-to-end.
    """
    id: int
    tenant_id: int
    context_object_id: int
    relationship_id: int | None
    source_record_id: str
    insight_type: str
    claim: str
    severity: str
    citations: list[InsightCitationDetail]
    computation: dict | None
    status: str
    created_at: datetime
    reasoning_prompt: str | None
    source_context_object_name: str
    source_record: dict
    related_records: list[RelatedRecordGroup]
    authorized_roles: list[str]


@router.get("/{insight_id}/detail", response_model=InsightDetailResponse)
async def get_insight_detail(
    insight_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Reconstructs the full picture behind an Insight, live from current
    data: the rule that fired, every cited field's description, and the
    complete underlying records (source + every confirmed relationship's
    target) — not just the narrow citations. "Live" is deliberate, not an
    oversight: if the PO or contract has since been amended, the
    drill-down should show what's true *now*, same as re-running /advance
    re-checks current data rather than trusting a stale snapshot.
    """
    result = await session.execute(
        select(Insight).where(Insight.id == insight_id, Insight.tenant_id == tenant_id)
    )
    insight = result.scalar()
    if insight is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found")

    source_result = await session.execute(
        select(ContextObject).where(
            ContextObject.id == insight.context_object_id, ContextObject.tenant_id == tenant_id
        )
    )
    source = source_result.scalar()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This Insight's Context Object no longer exists")

    relationship_result = await session.execute(
        select(Relationship).where(
            Relationship.id == insight.relationship_id, Relationship.tenant_id == tenant_id
        )
    )
    relationship = relationship_result.scalar()

    instance_id = int(insight.source_record_id) if source.source_type == "application" else None
    record_id = insight.source_record_id if source.source_type == "connector" else None
    source_record = await get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    ) or {}

    additional_context = await assemble_context(session, source, source_record)

    candidates = await get_related_context_objects(session, tenant_id, source)
    descriptions_by_object_name = {
        name: await get_context_object_attribute_descriptions(session, context_object.id, tenant_id)
        for name, context_object in candidates.items()
    }

    enriched_citations = []
    for citation in insight.citations:
        matched = match_citation_source(citation.get("source", ""), candidates)
        description = (
            descriptions_by_object_name.get(matched.name, {}).get(citation.get("field"))
            if matched is not None
            else None
        )
        enriched_citations.append(
            InsightCitationDetail(
                source=citation.get("source", ""),
                field=citation.get("field", ""),
                value=citation.get("value", ""),
                description=description,
            )
        )

    related_records = [
        RelatedRecordGroup(context_object_name=name, records=records)
        for name, records in additional_context.items()
        if records
    ]

    authorized_roles = await get_authorized_roles(session, tenant_id, insight)

    return InsightDetailResponse(
        id=insight.id,
        tenant_id=insight.tenant_id,
        context_object_id=insight.context_object_id,
        relationship_id=insight.relationship_id,
        source_record_id=insight.source_record_id,
        insight_type=insight.insight_type,
        claim=insight.claim,
        severity=insight.severity,
        citations=enriched_citations,
        computation=insight.computation,
        status=insight.status,
        created_at=insight.created_at,
        reasoning_prompt=(
            relationship.reasoning_prompt if relationship else source.self_reasoning_prompt
        ),
        source_context_object_name=source.name,
        source_record=source_record,
        related_records=related_records,
        authorized_roles=sorted(authorized_roles),
    )
