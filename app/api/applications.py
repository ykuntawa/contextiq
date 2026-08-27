"""Application routes (EP2)."""
from datetime import datetime

from arq import ArqRedis
from sqlalchemy import delete, func, select, update

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, model_validator

from app.api.insights import InsightResponse, to_insight_response
from app.auth import CurrentUser, get_current_user, get_tenant_id, require_admin
from app.db import AsyncSession, get_session
from app.models import (
    Application,
    ApplicationDocument,
    ApplicationInstance,
    Approval,
    ContextObject,
    ExtractedField,
    FieldDefinition,
    Insight,
    InstanceCreationTrigger,
    LLMUsageRecord,
    StandardField,
    StateDefinition,
    TenantLLMConfig,
    TransitionRule,
)
from app.queue import get_arq_pool
from app.llm.pricing import estimate_cost_usd
from app.llm.protocol import LLMProviderError
from app.services.context_objects import get_context_object_by_id
from app.services.extraction import run_extraction
from app.services.instance_transitions import (
    auto_advance_instance,
    get_blocking_insights,
    get_matching_creation_triggers,
    has_blocking_insight,
    resolve_pending_transition,
)
from app.services.transitions import validate_condition_expr
from app.storage import FileStorage, get_storage

router = APIRouter(prefix="/applications", tags=["applications"])


async def _get_application_or_404(
    session: AsyncSession, application_id: int, tenant_id: int
) -> Application:
    """Fetch an Application scoped to the caller's tenant, or raise 404."""
    result = await session.execute(
        select(Application).where(
            Application.id == application_id, Application.tenant_id == tenant_id
        )
    )
    application = result.scalar()
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return application


async def _get_instance_or_404(
    session: AsyncSession, application_id: int, instance_id: int, tenant_id: int
) -> ApplicationInstance:
    """Fetch an ApplicationInstance scoped to the given Application + tenant, or raise 404."""
    result = await session.execute(
        select(ApplicationInstance).where(
            ApplicationInstance.id == instance_id,
            ApplicationInstance.application_id == application_id,
            ApplicationInstance.tenant_id == tenant_id,
        )
    )
    instance = result.scalar()
    if instance is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application instance not found")
    return instance


async def _instance_cited_by_insight(
    session: AsyncSession, application_id: int, instance_id: int, tenant_id: int
) -> bool:
    """
    True if any Insight cites this instance as its source_record — same
    "an Insight is a real finding, not disposable config" reasoning as
    DELETE /context-objects/{id}'s guard. Looked up via the Context
    Object(s) wrapping this Application, same join `has_blocking_insight`
    uses, just without the severity/status filter (any Insight blocks
    deletion here, not just open+high).
    """
    context_object_ids_result = await session.execute(
        select(ContextObject.id).where(
            ContextObject.source_type == "application",
            ContextObject.source_id == application_id,
            ContextObject.tenant_id == tenant_id,
        )
    )
    context_object_ids = context_object_ids_result.scalars().all()
    if not context_object_ids:
        return False

    result = await session.execute(
        select(Insight.id)
        .where(
            Insight.context_object_id.in_(context_object_ids),
            Insight.source_record_id == str(instance_id),
            Insight.tenant_id == tenant_id,
        )
        .limit(1)
    )
    return result.scalar() is not None


async def _delete_instance_cascade(
    session: AsyncSession, instance_id: int, tenant_id: int
) -> None:
    """
    Delete one ApplicationInstance's dependents (Approval, ExtractedField,
    ApplicationDocument, LLMUsageRecord) then the instance itself. Doesn't
    commit — callers batch this across multiple instances (see
    delete_application) or commit immediately after one call (see
    delete_application_instance).
    """
    await session.execute(
        delete(Approval).where(
            Approval.application_instance_id == instance_id, Approval.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(ExtractedField).where(
            ExtractedField.application_instance_id == instance_id, ExtractedField.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(ApplicationDocument).where(
            ApplicationDocument.application_instance_id == instance_id,
            ApplicationDocument.tenant_id == tenant_id,
        )
    )
    await session.execute(
        delete(LLMUsageRecord).where(
            LLMUsageRecord.application_instance_id == instance_id, LLMUsageRecord.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(ApplicationInstance).where(
            ApplicationInstance.id == instance_id, ApplicationInstance.tenant_id == tenant_id
        )
    )


async def _get_flagged_state_or_400(
    session: AsyncSession, application_id: int, tenant_id: int, flag_column, flag_name: str
) -> StateDefinition:
    """
    Fetch the Application's one StateDefinition with the given boolean flag
    set (is_initial or is_rejection_state), or 400 if none is configured.
    Shared helper since both flags follow the same "at most one, enforced at
    the API layer" pattern.
    """
    result = await session.execute(
        select(StateDefinition).where(
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
            flag_column.is_(True),
        )
    )
    state = result.scalar()
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No {flag_name} state configured for this Application — mark one StateDefinition as {flag_name}",
        )
    return state


class ApplicationCreate(BaseModel):
    """Create-draft request — no extraction/state-machine config yet."""
    name: str
    description: str | None = None


class ApplicationResponse(BaseModel):
    """Application response."""
    id: int
    tenant_id: int
    name: str
    doc_type_name: str | None
    description: str | None
    status: str

    class Config:
        from_attributes = True


class ApplicationInstanceCreate(BaseModel):
    """
    Create-instance request. is_test marks a config-time validation instance
    (sample document). field_values, if given, are persisted as
    ExtractedField rows at confidence=1.0 (human-supplied or
    human-confirmed, not an LLM guess) — either manually typed by the user,
    or the reviewed/edited result of a prior test-extraction preview on the
    Create Instance page. Keys not matching a FieldDefinition are ignored.
    """
    is_test: bool = False
    field_values: dict[str, str] | None = None


class ApplicationInstanceResponse(BaseModel):
    """Application instance response — one real record governed by an Application definition."""
    id: int
    application_id: int
    tenant_id: int
    state: str
    is_test: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ApplicationInstanceStateUpdate(BaseModel):
    """Manual state override — no transition rules enforced (see rule-engine-driven transition endpoint for that)."""
    state: str


class ApprovalResponse(BaseModel):
    """Approval record response. decision is 'approved' or 'rejected'."""
    id: int
    application_instance_id: int
    transition_rule_id: int
    approved_by_user_id: int
    decision: str
    approved_at: datetime

    class Config:
        from_attributes = True


class ApplicationDocumentResponse(BaseModel):
    """Uploaded document response."""
    id: int
    application_instance_id: int
    tenant_id: int
    filename: str
    file_path: str
    content_type: str | None
    uploaded_at: datetime

    class Config:
        from_attributes = True


class ExtractedFieldPreview(BaseModel):
    """One field's canned/extracted value — same shape whether canned (step 1) or LLM-produced (step 2+)."""
    field_name: str
    field_type: str
    value: str
    confidence: float


class TestExtractionResponse(BaseModel):
    """
    Test-extraction result: field previews plus this specific call's token
    usage — None fields mean the canned fallback ran, not a real LLM call.
    cache_read_input_tokens > 0 means part of this call was served from
    Anthropic's prompt cache (e.g. re-testing the same sample document).
    """
    fields: list[ExtractedFieldPreview]
    input_tokens: int | None
    output_tokens: int | None
    cache_creation_input_tokens: int | None
    cache_read_input_tokens: int | None
    estimated_cost_usd: float | None


class ExtractedFieldRecord(BaseModel):
    """A persisted ExtractedField row — read-only view, doesn't trigger extraction."""
    id: int
    application_instance_id: int
    field_name: str
    value: str
    confidence: float
    created_at: datetime

    class Config:
        from_attributes = True


class FieldDefinitionCreate(BaseModel):
    """
    Define one field of an Application's extraction schema.

    Either pin to an existing StandardField (field_name/field_type are then
    taken from it, not from this request) or define a fully custom field by
    supplying field_name/field_type directly.
    """
    standard_field_id: int | None = None
    field_name: str | None = None
    field_type: str | None = None
    is_required: bool = False
    is_duplicate_match_field: bool = False
    extraction_prompt: str | None = None

    @model_validator(mode="after")
    def _require_name_and_type_for_custom_fields(self):
        if self.standard_field_id is None and (not self.field_name or not self.field_type):
            raise ValueError(
                "field_name and field_type are required when standard_field_id is not given"
            )
        return self


class FieldDefinitionUpdate(BaseModel):
    """
    Partial update to an existing field — most commonly editing
    extraction_prompt after seeing test-extraction results, but any of these
    can be changed. Omitted fields are left unchanged.
    """
    field_name: str | None = None
    field_type: str | None = None
    is_required: bool | None = None
    is_duplicate_match_field: bool | None = None
    extraction_prompt: str | None = None


class ApplicationUsageResponse(BaseModel):
    """Aggregated LLM token usage/cost for an Application, summed across all instances."""
    application_id: int
    call_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_estimated_cost_usd: float


class InstanceUsageResponse(BaseModel):
    """Aggregated LLM token usage/cost for a single ApplicationInstance."""
    application_instance_id: int
    call_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_estimated_cost_usd: float


class FieldDefinitionResponse(BaseModel):
    """Field definition response."""
    id: int
    application_id: int
    tenant_id: int
    standard_field_id: int | None
    field_name: str
    field_type: str
    is_required: bool
    is_duplicate_match_field: bool
    extraction_prompt: str | None

    class Config:
        from_attributes = True


class StateDefinitionCreate(BaseModel):
    """
    Define one state in an Application's state machine. is_rejection_state
    marks this as the target for the reject endpoint; is_initial marks this
    as the state new instances start in — both "at most one per
    Application," setting either here unsets any previous holder.
    """
    name: str
    is_terminal: bool = False
    is_rejection_state: bool = False
    is_initial: bool = False


class StateDefinitionUpdate(BaseModel):
    """
    Partial update to an existing state — most commonly retrofitting
    is_initial/is_rejection_state onto a state that was created before those
    flags existed. Omitted fields are left unchanged. Setting is_initial or
    is_rejection_state to True unsets it on any other StateDefinition for
    this Application first, same "at most one" rule as creation.
    """
    name: str | None = None
    is_terminal: bool | None = None
    is_rejection_state: bool | None = None
    is_initial: bool | None = None


class StateDefinitionResponse(BaseModel):
    """State definition response."""
    id: int
    application_id: int
    tenant_id: int
    name: str
    is_terminal: bool
    is_rejection_state: bool
    is_initial: bool

    class Config:
        from_attributes = True


class TransitionRuleCreate(BaseModel):
    """Define one allowed transition in an Application's state machine."""
    from_state: str
    to_state: str
    condition_expr: str | None = None
    requires_approval: bool = False
    approver_role: str | None = None

    @model_validator(mode="after")
    def _require_approver_role_when_gated(self):
        if self.requires_approval and not self.approver_role:
            raise ValueError("approver_role is required when requires_approval is set")
        return self


class TransitionRuleResponse(BaseModel):
    """Transition rule response."""
    id: int
    application_id: int
    tenant_id: int
    from_state: str
    to_state: str
    condition_expr: str | None
    requires_approval: bool
    approver_role: str | None

    class Config:
        from_attributes = True


class TransitionRuleUpdate(BaseModel):
    """
    Partial update to an existing transition — e.g. adjusting condition_expr
    or toggling approval gating after seeing how a workflow actually
    behaves. Omitted fields are left unchanged. condition_expr, if given, is
    re-validated the same way as on create.
    """
    from_state: str | None = None
    to_state: str | None = None
    condition_expr: str | None = None
    requires_approval: bool | None = None
    approver_role: str | None = None


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create_application(
    request: ApplicationCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Create a draft Application (name + description only)."""
    application = Application(
        tenant_id=tenant_id,
        name=request.name,
        description=request.description,
    )
    session.add(application)
    await session.commit()
    await session.refresh(application)

    return application


@router.get("", response_model=list[ApplicationResponse])
async def list_applications(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List Applications for the current tenant."""
    result = await session.execute(
        select(Application).where(Application.tenant_id == tenant_id)
    )
    return result.scalars().all()


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_application(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Delete an Application and everything under it — FieldDefinitions,
    StateDefinitions, TransitionRules, and every instance's own dependents
    (Approval, ExtractedField, ApplicationDocument, LLMUsageRecord). Didn't
    exist before this (only individual states/transitions had DELETE) —
    added for cleaning up scratch/test Applications, e.g. ones built early
    on to test the generic state-machine engine itself rather than a real
    document type.

    Refuses (409) if any of its instances is cited by an Insight (see
    _instance_cited_by_insight) — same "an Insight is a real finding, not
    disposable config" reasoning as DELETE /context-objects/{id}. Doesn't
    check Context Objects wrapping this Application at all otherwise: a
    Context Object with a dangling source_id just resolves to nothing on
    the next traversal, same graceful-degradation behavior as a
    Relationship pointing at a deleted Context Object by name.
    """
    await _get_application_or_404(session, application_id, tenant_id)

    instance_ids_result = await session.execute(
        select(ApplicationInstance.id).where(
            ApplicationInstance.application_id == application_id,
            ApplicationInstance.tenant_id == tenant_id,
        )
    )
    instance_ids = instance_ids_result.scalars().all()

    for instance_id in instance_ids:
        if await _instance_cited_by_insight(session, application_id, instance_id, tenant_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Instance {instance_id} is cited by an Insight — delete that instance's "
                    "Insight dependency first, or leave this Application in place"
                ),
            )

    for instance_id in instance_ids:
        await _delete_instance_cascade(session, instance_id, tenant_id)

    await session.execute(
        delete(FieldDefinition).where(
            FieldDefinition.application_id == application_id, FieldDefinition.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(StateDefinition).where(
            StateDefinition.application_id == application_id, StateDefinition.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(TransitionRule).where(
            TransitionRule.application_id == application_id, TransitionRule.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(LLMUsageRecord).where(
            LLMUsageRecord.application_id == application_id, LLMUsageRecord.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(Application).where(Application.id == application_id, Application.tenant_id == tenant_id)
    )
    await session.commit()


@router.post("/{application_id}/publish", response_model=ApplicationResponse)
async def publish_application(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Move an Application from draft to live. Validates the config is usable
    before allowing it — at least one FieldDefinition, at least one
    StateDefinition, an is_initial state, and at least one is_terminal
    state configured — so a bad publish fails here with a clear reason
    instead of the first real instance creation failing later with a less
    contextual error.

    Once live, POST .../instances is allowed for real (non-test) instances
    — see that endpoint. Test instances keep working in draft regardless;
    validating extraction_prompt/fields against a sample document before
    publishing is the whole point of test-extraction.
    """
    application = await _get_application_or_404(session, application_id, tenant_id)

    field_count = (
        await session.execute(
            select(func.count(FieldDefinition.id)).where(
                FieldDefinition.application_id == application_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
    ).scalar_one()
    if field_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Can't publish — no fields defined yet"
        )

    state_count = (
        await session.execute(
            select(func.count(StateDefinition.id)).where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
            )
        )
    ).scalar_one()
    if state_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Can't publish — no states defined yet"
        )

    await _get_flagged_state_or_400(
        session, application_id, tenant_id, StateDefinition.is_initial, "is_initial"
    )

    terminal_count = (
        await session.execute(
            select(func.count(StateDefinition.id)).where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
                StateDefinition.is_terminal.is_(True),
            )
        )
    ).scalar_one()
    if terminal_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can't publish — no terminal state configured (mark at least one state as terminal)",
        )

    application.status = "live"
    await session.commit()
    await session.refresh(application)

    return application


@router.post(
    "/{application_id}/instances",
    response_model=ApplicationInstanceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_application_instance(
    application_id: int,
    request: ApplicationInstanceCreate = ApplicationInstanceCreate(),
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Create a new instance of an Application. is_test=True marks it as a
    config-time validation instance (e.g. testing extraction_prompt/fields
    against a sample document before publishing) rather than a real record —
    everything else (document upload, extraction) works identically either way.
    Real (is_test=False) instances require the Application to be published
    (status="live") first — see POST .../publish. Test instances are exempt,
    since testing before publishing is the point.

    Starts in the Application's designated is_initial StateDefinition — 400s
    if none is configured, rather than silently starting in a state that
    matches nothing (see ApplicationInstance.state docstring).
    """
    application = await _get_application_or_404(session, application_id, tenant_id)
    if not request.is_test and application.status != "live":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Application must be published before real instances can be created — use POST .../publish",
        )

    initial_state = await _get_flagged_state_or_400(
        session, application_id, tenant_id, StateDefinition.is_initial, "is_initial"
    )

    instance = ApplicationInstance(
        tenant_id=tenant_id,
        application_id=application_id,
        is_test=request.is_test,
        state=initial_state.name,
    )
    session.add(instance)
    await session.flush()

    if request.field_values:
        valid_field_names = set(
            (
                await session.execute(
                    select(FieldDefinition.field_name).where(
                        FieldDefinition.application_id == application_id,
                        FieldDefinition.tenant_id == tenant_id,
                    )
                )
            ).scalars().all()
        )
        session.add_all(
            [
                ExtractedField(
                    tenant_id=tenant_id,
                    application_instance_id=instance.id,
                    field_name=field_name,
                    value=value,
                    confidence=1.0,
                )
                for field_name, value in request.field_values.items()
                if field_name in valid_field_names
            ]
        )
        await session.flush()

    # The field values needed to evaluate a condition may already be known
    # at creation time (manual entry, or a reviewed extraction preview) —
    # settle into wherever they lead immediately rather than sitting in the
    # initial state waiting for a manual /advance.
    await auto_advance_instance(session, application_id, instance, tenant_id)

    await session.commit()
    await session.refresh(instance)

    await _fire_creation_triggers(session, arq_pool, application_id, instance, tenant_id)

    return instance


@router.get("/{application_id}/instances", response_model=list[ApplicationInstanceResponse])
async def list_application_instances(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List instances of an Application."""
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(ApplicationInstance).where(
            ApplicationInstance.application_id == application_id,
            ApplicationInstance.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.delete(
    "/{application_id}/instances/{instance_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_application_instance(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Delete one instance and its dependents (Approval, ExtractedField,
    ApplicationDocument, LLMUsageRecord) — didn't exist before this; the
    only prior way to retire an instance was /cancel, which changes state
    but keeps the row (an audit trail, appropriate for real records, not
    for pruning scratch/test data). Refuses (409) if an Insight cites this
    instance as its source_record — see _instance_cited_by_insight.
    """
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    if await _instance_cited_by_insight(session, application_id, instance_id, tenant_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This instance is cited by an Insight — it isn't disposable test data",
        )

    await _delete_instance_cascade(session, instance_id, tenant_id)
    await session.commit()


async def _fire_creation_triggers(
    session: AsyncSession,
    arq_pool: ArqRedis,
    application_id: int,
    instance: ApplicationInstance,
    tenant_id: int,
) -> None:
    """
    Enqueue create_triggered_instance_job for every InstanceCreationTrigger
    matching this instance's *current* state — called after a governed
    state change settles (see InstanceCreationTrigger model docstring for
    exactly which endpoints check, and why manual /state, /reject, /cancel
    don't). Checks once against the final state, not per-hop inside
    auto_advance_instance's loop — a trigger on a transient intermediate
    state won't fire; documented as a known v1 scope limit, not solved
    here, same as stakeholder routing's earlier source-object-only scope
    note.
    """
    triggers = await get_matching_creation_triggers(session, application_id, instance.state, tenant_id)
    for trigger in triggers:
        await arq_pool.enqueue_job("create_triggered_instance_job", trigger.id, instance.id, tenant_id)


class InstanceCreationTriggerCreate(BaseModel):
    """
    Define an auto-create rule: when this Application's instance reaches
    source_state_name, create an instance of whatever
    target_context_object_id wraps. field_mapping
    ({target_field_name: source_field_name}) is not validated against
    either side's real FieldDefinitions at creation — same lenient
    convention as ApplicationInstanceCreate. field_values ("keys not
    matching a FieldDefinition are ignored"): an unmapped or mismatched
    field just doesn't populate anything at execution time, not a 400 here.
    """
    source_state_name: str
    target_context_object_id: int
    field_mapping: dict[str, str]


class InstanceCreationTriggerResponse(BaseModel):
    """Instance creation trigger response."""
    id: int
    tenant_id: int
    source_application_id: int
    source_state_name: str
    target_context_object_id: int
    field_mapping: dict[str, str]
    created_at: datetime

    class Config:
        from_attributes = True


@router.post(
    "/{application_id}/creation-triggers",
    response_model=InstanceCreationTriggerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_instance_creation_trigger(
    application_id: int,
    request: InstanceCreationTriggerCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add an auto-create rule to this Application. target_context_object_id
    is validated as a real Context Object in this tenant — it may wrap
    either an Application or a Connector (see InstanceCreationTrigger's
    docstring for what each means at execution time); source_state_name is
    not validated against real states (same soft-reference convention as
    TransitionRule.from_state/to_state).
    """
    await _get_application_or_404(session, application_id, tenant_id)
    target = await get_context_object_by_id(session, request.target_context_object_id, tenant_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target Context Object not found")

    trigger = InstanceCreationTrigger(
        tenant_id=tenant_id,
        source_application_id=application_id,
        source_state_name=request.source_state_name,
        target_context_object_id=request.target_context_object_id,
        field_mapping=request.field_mapping,
    )
    session.add(trigger)
    await session.commit()
    await session.refresh(trigger)

    return trigger


@router.get("/{application_id}/creation-triggers", response_model=list[InstanceCreationTriggerResponse])
async def list_instance_creation_triggers(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List this Application's auto-create rules."""
    await _get_application_or_404(session, application_id, tenant_id)
    result = await session.execute(
        select(InstanceCreationTrigger).where(
            InstanceCreationTrigger.source_application_id == application_id,
            InstanceCreationTrigger.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.delete(
    "/{application_id}/creation-triggers/{trigger_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_instance_creation_trigger(
    application_id: int,
    trigger_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Remove an auto-create rule."""
    result = await session.execute(
        select(InstanceCreationTrigger).where(
            InstanceCreationTrigger.id == trigger_id,
            InstanceCreationTrigger.source_application_id == application_id,
            InstanceCreationTrigger.tenant_id == tenant_id,
        )
    )
    trigger = result.scalar()
    if trigger is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trigger not found")

    await session.delete(trigger)
    await session.commit()


@router.patch(
    "/{application_id}/instances/{instance_id}/state",
    response_model=ApplicationInstanceResponse,
)
async def set_application_instance_state(
    application_id: int,
    instance_id: int,
    request: ApplicationInstanceStateUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Manual state override — sets state directly, no TransitionRule/approval
    checks. An escape hatch (admin correction, testing), not the normal path;
    the rule-engine-driven transition endpoint (next task) is what enforces
    condition_expr/requires_approval.
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    instance.state = request.state
    await session.commit()
    await session.refresh(instance)

    return instance


@router.post(
    "/{application_id}/instances/{instance_id}/advance",
    response_model=ApplicationInstanceResponse,
)
async def advance_application_instance(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Governed transition: resolves the correct next TransitionRule via the
    engine (app/services/transitions.py) from the instance's current state
    and ExtractedField values. Applies it immediately if requires_approval
    is false; otherwise state does NOT change — use /approve instead, which
    is the only way to advance an approval-gated transition.

    Also refuses (409) if the instance has an open, high-severity Insight —
    see app/services/instance_transitions.py's has_blocking_insight. A
    stakeholder resolving or disputing it via PATCH /insights/{id}/resolve
    is what clears this.
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    if await has_blocking_insight(session, application_id, instance_id, tenant_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This instance has an open high-severity Insight that must be resolved or disputed before it can advance",
        )

    rule = await resolve_pending_transition(session, application_id, instance, tenant_id)
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No transition rule matches current state {instance.state!r} and field values",
        )

    if rule.requires_approval:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Transition to {rule.to_state!r} requires approval from "
                f"{rule.approver_role!r} — use POST .../approve"
            ),
        )

    instance.state = rule.to_state
    await session.commit()
    await session.refresh(instance)

    await _fire_creation_triggers(session, arq_pool, application_id, instance, tenant_id)

    return instance


@router.get(
    "/{application_id}/instances/{instance_id}/pending-transition",
    response_model=TransitionRuleResponse | None,
)
async def get_pending_transition(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Resolve (without applying) the one TransitionRule that currently applies
    to this instance, or null if none does. Read-only counterpart to
    /advance's resolution step — lets the frontend decide what to show:
    Approve/Reject when the pending rule requires_approval, or a manual
    state-override control otherwise (nothing to bypass in that case).
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)
    return await resolve_pending_transition(session, application_id, instance, tenant_id)


@router.get(
    "/{application_id}/instances/{instance_id}/blocking-insights",
    response_model=list[InsightResponse],
)
async def get_instance_blocking_insights(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Read-only counterpart to the 409 that /advance and /approve raise —
    lets the frontend show *what's* blocking (claim, severity, citations)
    and offer Resolve/Dispute inline, instead of surfacing only a generic
    error after a failed click. See get_blocking_insights.
    """
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)
    insights = await get_blocking_insights(session, application_id, instance_id, tenant_id)
    return [await to_insight_response(session, tenant_id, i) for i in insights]


@router.post(
    "/{application_id}/instances/{instance_id}/approve",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def approve_application_instance_transition(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(get_current_user),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Approve the pending transition (resolved the same way /advance does) —
    creates an Approval row and, only then, advances the instance's state.
    Requires the caller's role to match TransitionRule.approver_role.

    Also refuses (409) if the instance has an open, high-severity Insight —
    an approver's role authorizes the transition itself, not skipping an
    unresolved finding raised against this same record.
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    if await has_blocking_insight(session, application_id, instance_id, tenant_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This instance has an open high-severity Insight that must be resolved or disputed before it can advance",
        )

    rule = await resolve_pending_transition(session, application_id, instance, tenant_id)
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No transition rule matches current state {instance.state!r} and field values",
        )

    if not rule.requires_approval:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Transition to {rule.to_state!r} doesn't require approval — use POST .../advance",
        )

    if current_user.role != rule.approver_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Transition to {rule.to_state!r} requires approval from {rule.approver_role!r}",
        )

    approval = Approval(
        tenant_id=tenant_id,
        application_instance_id=instance_id,
        transition_rule_id=rule.id,
        approved_by_user_id=current_user.user_id,
        decision="approved",
    )
    session.add(approval)

    instance.state = rule.to_state

    await session.commit()
    await session.refresh(approval)

    await _fire_creation_triggers(session, arq_pool, application_id, instance, tenant_id)

    return approval


@router.post(
    "/{application_id}/instances/{instance_id}/reject",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def reject_application_instance_transition(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(get_current_user),
):
    """
    Reject the pending transition (resolved the same way /approve does) —
    creates an Approval row with decision="rejected" and moves the instance
    to the Application's designated is_rejection_state StateDefinition
    instead of the rule's normal to_state. Same approver-role check as
    /approve. 400s if the Application has no rejection state configured.
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    rule = await resolve_pending_transition(session, application_id, instance, tenant_id)
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No transition rule matches current state {instance.state!r} and field values",
        )

    if not rule.requires_approval:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Transition to {rule.to_state!r} doesn't require approval — nothing to reject",
        )

    if current_user.role != rule.approver_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Transition to {rule.to_state!r} requires approval from {rule.approver_role!r}",
        )

    rejection_state = await _get_flagged_state_or_400(
        session, application_id, tenant_id, StateDefinition.is_rejection_state, "is_rejection_state"
    )

    approval = Approval(
        tenant_id=tenant_id,
        application_instance_id=instance_id,
        transition_rule_id=rule.id,
        approved_by_user_id=current_user.user_id,
        decision="rejected",
    )
    session.add(approval)

    instance.state = rejection_state.name

    await session.commit()
    await session.refresh(approval)

    return approval


@router.get(
    "/{application_id}/instances/{instance_id}/approvals",
    response_model=list[ApprovalResponse],
)
async def list_instance_approvals(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Approval/rejection history for an instance — lets the frontend show a
    terminal state's outcome (approved vs. rejected) without a redundant
    'outcome' column on ApplicationInstance itself.
    """
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    result = await session.execute(
        select(Approval)
        .where(
            Approval.application_instance_id == instance_id,
            Approval.tenant_id == tenant_id,
        )
        .order_by(Approval.approved_at)
    )
    return result.scalars().all()


@router.post(
    "/{application_id}/instances/{instance_id}/cancel",
    response_model=ApplicationInstanceResponse,
)
async def cancel_application_instance(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    current_user: CurrentUser = Depends(require_admin),
):
    """
    Admin override: move an instance straight to the Application's
    designated rejection-target state, from any current state — unlike
    /reject, this doesn't require a pending approval-gated transition to
    exist first. No Approval row is created (unlike /approve, /reject) —
    this is a state change only, same audit level as the existing manual
    PATCH .../state override, just Admin-gated and terminal-state-agnostic.
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)
    rejection_state = await _get_flagged_state_or_400(
        session, application_id, tenant_id, StateDefinition.is_rejection_state, "is_rejection_state"
    )

    instance.state = rejection_state.name
    await session.commit()
    await session.refresh(instance)

    return instance


@router.post(
    "/{application_id}/instances/{instance_id}/documents",
    response_model=ApplicationDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_application_document(
    application_id: int,
    instance_id: int,
    file: UploadFile,
    skip_extraction: bool = False,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    storage: FileStorage = Depends(get_storage),
    arq_pool: ArqRedis = Depends(get_arq_pool),
):
    """
    Upload a document to an ApplicationInstance (one real contract), storing
    it via the configured FileStorage backend (local disk today; S3-compatible
    later via config, see app/storage/). Enqueues extract_instance_fields_job
    (app/workers/worker.py) so extraction runs automatically in the
    background — the upload response doesn't wait on it. Also enqueues
    embed_document_job so the document becomes searchable via /ask —
    unconditionally, since embedding and structured extraction are unrelated
    concerns (see skip_extraction below, which only affects extraction).

    skip_extraction=true attaches the document for reference only, without
    enqueueing that job — used by the Create Instance page's document-upload
    path, where extraction already ran as a preview (test-extraction) and
    the user's reviewed values were passed to instance creation directly;
    re-extracting here would silently overwrite what they just confirmed.
    """
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    filename = file.filename or "unnamed"
    content = await file.read()
    file_path = await storage.save(tenant_id, filename, content)

    document = ApplicationDocument(
        tenant_id=tenant_id,
        application_instance_id=instance_id,
        filename=filename,
        file_path=file_path,
        content_type=file.content_type,
    )
    session.add(document)
    await session.commit()
    await session.refresh(document)

    if not skip_extraction:
        await arq_pool.enqueue_job(
            "extract_instance_fields_job", application_id, instance_id, tenant_id
        )
    await arq_pool.enqueue_job("embed_document_job", document.id, tenant_id)

    return document


@router.get(
    "/{application_id}/instances/{instance_id}/documents",
    response_model=list[ApplicationDocumentResponse],
)
async def list_application_documents(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List documents uploaded to an ApplicationInstance."""
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    result = await session.execute(
        select(ApplicationDocument).where(
            ApplicationDocument.application_instance_id == instance_id,
            ApplicationDocument.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.get("/{application_id}/instances/{instance_id}/documents/{document_id}/content")
async def get_application_document_content(
    application_id: int,
    instance_id: int,
    document_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    storage: FileStorage = Depends(get_storage),
):
    """
    Raw bytes of an uploaded document, for previewing/downloading — the
    piece that was missing: upload and list-metadata existed, nothing ever
    served content back. `Content-Disposition: inline` lets a browser render
    a PDF/image/text response directly (e.g. in an <iframe>) rather than
    forcing a download; docx/xlsx aren't natively renderable by a browser
    either way, so the frontend fetches them the same way and converts them
    client-side.
    """
    result = await session.execute(
        select(ApplicationDocument).where(
            ApplicationDocument.id == document_id,
            ApplicationDocument.application_instance_id == instance_id,
            ApplicationDocument.tenant_id == tenant_id,
        )
    )
    document = result.scalar()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    content = await storage.read(document.file_path)
    return Response(
        content=content,
        media_type=document.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{document.filename}"'},
    )


@router.get(
    "/{application_id}/instances/{instance_id}/fields",
    response_model=list[ExtractedFieldRecord],
)
async def list_extracted_fields(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Read the instance's currently persisted ExtractedField values — unlike
    POST .../extract, this never triggers (re-)extraction, just reads what's
    already there.
    """
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    result = await session.execute(
        select(ExtractedField).where(
            ExtractedField.application_instance_id == instance_id,
            ExtractedField.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.post(
    "/{application_id}/instances/{instance_id}/extract",
    response_model=list[ExtractedFieldPreview],
)
async def extract_application_instance_fields(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Manual extraction trigger — e.g. re-running extraction from a UI action.
    Documents also trigger this automatically on upload (see
    upload_application_document / app/workers/worker.py's extract_instance_fields_job);
    this endpoint exists for on-demand re-runs. Uses a real LLM call when the
    tenant has a key configured and the document is a supported type
    (pdf/docx/xlsx/txt); canned otherwise — see app/services/extraction.py.
    Auto-advances afterward — newly-extracted values may now satisfy a
    non-gated transition's condition (see auto_advance_instance).
    """
    instance = await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    try:
        run_result = await run_extraction(session, tenant_id, application_id, instance_id)
    except LLMProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

    await auto_advance_instance(session, application_id, instance, tenant_id)
    await session.commit()

    return [ExtractedFieldPreview(**r.__dict__) for r in run_result.fields]


@router.post(
    "/{application_id}/test-extraction",
    response_model=TestExtractionResponse,
)
async def test_extraction(
    application_id: int,
    file: UploadFile,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
    storage: FileStorage = Depends(get_storage),
):
    """
    Test the Application's current fields/prompts against a sample document,
    directly from the Admin config screen. Runs synchronously (unlike the
    normal upload flow, which enqueues a background job) so results — value +
    confidence per field, using whatever extraction_prompt is set right now —
    come back in the response immediately.

    Deliberately does NOT persist ExtractedField rows (persist_fields=False)
    — this is a preview to judge prompt quality, not real business data.
    Token usage/cost IS still recorded (a real LLM call costs real money
    regardless), tagged purpose="test_extraction" so it's distinguishable
    from real extraction cost.

    Reuses a single is_test ApplicationInstance per Application (created once,
    found thereafter) rather than creating a new one on every test, so
    repeated testing doesn't pile up instances in the Workspace — this is
    just an anchor for the uploaded sample document, not itself persisted data.
    """
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(ApplicationInstance)
        .where(
            ApplicationInstance.application_id == application_id,
            ApplicationInstance.tenant_id == tenant_id,
            ApplicationInstance.is_test.is_(True),
        )
        .order_by(ApplicationInstance.id)
        .limit(1)
    )
    test_instance = result.scalar()
    if test_instance is None:
        initial_state = await _get_flagged_state_or_400(
            session, application_id, tenant_id, StateDefinition.is_initial, "is_initial"
        )
        test_instance = ApplicationInstance(
            tenant_id=tenant_id,
            application_id=application_id,
            is_test=True,
            state=initial_state.name,
        )
        session.add(test_instance)
        await session.flush()

    filename = file.filename or "unnamed"
    content = await file.read()
    file_path = await storage.save(tenant_id, filename, content)

    document = ApplicationDocument(
        tenant_id=tenant_id,
        application_instance_id=test_instance.id,
        filename=filename,
        file_path=file_path,
        content_type=file.content_type,
    )
    session.add(document)
    await session.commit()

    try:
        run_result = await run_extraction(
            session,
            tenant_id,
            application_id,
            test_instance.id,
            persist_fields=False,
            purpose="test_extraction",
        )
    except LLMProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

    estimated_cost_usd = None
    if run_result.input_tokens is not None:
        llm_config = (
            await session.execute(
                select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id)
            )
        ).scalar()
        if llm_config is not None:
            estimated_cost_usd = estimate_cost_usd(
                llm_config.model, run_result.input_tokens, run_result.output_tokens
            )

    return TestExtractionResponse(
        fields=[ExtractedFieldPreview(**r.__dict__) for r in run_result.fields],
        input_tokens=run_result.input_tokens,
        output_tokens=run_result.output_tokens,
        cache_creation_input_tokens=run_result.cache_creation_input_tokens,
        cache_read_input_tokens=run_result.cache_read_input_tokens,
        estimated_cost_usd=estimated_cost_usd,
    )


@router.post(
    "/{application_id}/fields",
    response_model=FieldDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_field_definition(
    application_id: int,
    request: FieldDefinitionCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add a field to an Application's extraction schema.

    If standard_field_id is given, field_name/field_type are taken from that
    StandardField (ignoring any field_name/field_type in the request) so the
    field stays consistent with every other Application using the same
    standard field.
    """
    await _get_application_or_404(session, application_id, tenant_id)

    if request.standard_field_id is not None:
        result = await session.execute(
            select(StandardField).where(
                StandardField.id == request.standard_field_id,
                StandardField.tenant_id == tenant_id,
            )
        )
        standard_field = result.scalar()
        if standard_field is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Standard field not found"
            )
        field_name = standard_field.name
        field_type = standard_field.field_type
    else:
        field_name = request.field_name
        field_type = request.field_type

    field_definition = FieldDefinition(
        tenant_id=tenant_id,
        application_id=application_id,
        standard_field_id=request.standard_field_id,
        field_name=field_name,
        field_type=field_type,
        is_required=request.is_required,
        is_duplicate_match_field=request.is_duplicate_match_field,
        extraction_prompt=request.extraction_prompt,
    )
    session.add(field_definition)
    await session.commit()
    await session.refresh(field_definition)

    return field_definition


@router.get("/{application_id}/usage", response_model=ApplicationUsageResponse)
async def get_application_usage(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Aggregated LLM token usage/estimated cost for an Application, across all its instances."""
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(
            func.count(LLMUsageRecord.id),
            func.coalesce(func.sum(LLMUsageRecord.input_tokens), 0),
            func.coalesce(func.sum(LLMUsageRecord.output_tokens), 0),
            func.coalesce(func.sum(LLMUsageRecord.estimated_cost_usd), 0.0),
        ).where(
            LLMUsageRecord.application_id == application_id,
            LLMUsageRecord.tenant_id == tenant_id,
        )
    )
    call_count, total_input_tokens, total_output_tokens, total_estimated_cost_usd = result.one()

    return ApplicationUsageResponse(
        application_id=application_id,
        call_count=call_count,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        total_estimated_cost_usd=total_estimated_cost_usd,
    )


@router.get(
    "/{application_id}/instances/{instance_id}/usage",
    response_model=InstanceUsageResponse,
)
async def get_instance_usage(
    application_id: int,
    instance_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Aggregated LLM token usage/estimated cost for a single ApplicationInstance."""
    await _get_instance_or_404(session, application_id, instance_id, tenant_id)

    result = await session.execute(
        select(
            func.count(LLMUsageRecord.id),
            func.coalesce(func.sum(LLMUsageRecord.input_tokens), 0),
            func.coalesce(func.sum(LLMUsageRecord.output_tokens), 0),
            func.coalesce(func.sum(LLMUsageRecord.estimated_cost_usd), 0.0),
        ).where(
            LLMUsageRecord.application_instance_id == instance_id,
            LLMUsageRecord.tenant_id == tenant_id,
        )
    )
    call_count, total_input_tokens, total_output_tokens, total_estimated_cost_usd = result.one()

    return InstanceUsageResponse(
        application_instance_id=instance_id,
        call_count=call_count,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        total_estimated_cost_usd=total_estimated_cost_usd,
    )


@router.get("/{application_id}/fields", response_model=list[FieldDefinitionResponse])
async def list_field_definitions(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List FieldDefinitions for an Application — drives the config UI's field step."""
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(FieldDefinition).where(
            FieldDefinition.application_id == application_id,
            FieldDefinition.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.patch("/{application_id}/fields/{field_id}", response_model=FieldDefinitionResponse)
async def update_field_definition(
    application_id: int,
    field_id: int,
    request: FieldDefinitionUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Edit an existing field — most commonly extraction_prompt, after seeing
    what a test extraction actually produced. Persists immediately; the next
    extraction run (real or canned) picks up the change automatically since
    run_extraction always reads current FieldDefinition rows.
    """
    result = await session.execute(
        select(FieldDefinition).where(
            FieldDefinition.id == field_id,
            FieldDefinition.application_id == application_id,
            FieldDefinition.tenant_id == tenant_id,
        )
    )
    field_definition = result.scalar()
    if field_definition is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Field not found")

    for key, value in request.model_dump(exclude_unset=True).items():
        setattr(field_definition, key, value)

    await session.commit()
    await session.refresh(field_definition)

    return field_definition


@router.post(
    "/{application_id}/states",
    response_model=StateDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_state_definition(
    application_id: int,
    request: StateDefinitionCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add a state to an Application's state machine. If is_rejection_state or
    is_initial is set, unsets that flag on any other StateDefinition for this
    Application first — each is "at most one per Application."
    """
    await _get_application_or_404(session, application_id, tenant_id)

    if request.is_rejection_state:
        await session.execute(
            update(StateDefinition)
            .where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
                StateDefinition.is_rejection_state.is_(True),
            )
            .values(is_rejection_state=False)
        )

    if request.is_initial:
        await session.execute(
            update(StateDefinition)
            .where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
                StateDefinition.is_initial.is_(True),
            )
            .values(is_initial=False)
        )

    state_definition = StateDefinition(
        tenant_id=tenant_id,
        application_id=application_id,
        name=request.name,
        is_terminal=request.is_terminal,
        is_rejection_state=request.is_rejection_state,
        is_initial=request.is_initial,
    )
    session.add(state_definition)
    await session.commit()
    await session.refresh(state_definition)

    return state_definition


@router.patch("/{application_id}/states/{state_id}", response_model=StateDefinitionResponse)
async def update_state_definition(
    application_id: int,
    state_id: int,
    request: StateDefinitionUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Edit an existing state — e.g. retrofitting is_initial onto a state
    created before that flag existed (the create-time-only checkbox can't
    reach states that already exist).
    """
    result = await session.execute(
        select(StateDefinition).where(
            StateDefinition.id == state_id,
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
        )
    )
    state_definition = result.scalar()
    if state_definition is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="State not found")

    updates = request.model_dump(exclude_unset=True)

    if updates.get("is_rejection_state") is True:
        await session.execute(
            update(StateDefinition)
            .where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
                StateDefinition.is_rejection_state.is_(True),
            )
            .values(is_rejection_state=False)
        )
    if updates.get("is_initial") is True:
        await session.execute(
            update(StateDefinition)
            .where(
                StateDefinition.application_id == application_id,
                StateDefinition.tenant_id == tenant_id,
                StateDefinition.is_initial.is_(True),
            )
            .values(is_initial=False)
        )

    for key, value in updates.items():
        setattr(state_definition, key, value)

    await session.commit()
    await session.refresh(state_definition)

    return state_definition


@router.delete(
    "/{application_id}/states/{state_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_state_definition(
    application_id: int,
    state_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Delete a state. Any TransitionRule referencing this state's name (as
    from_state or to_state) is left in the DB but becomes unresolvable — see
    resolve_pending_transition (app/services/instance_transitions.py), which
    filters rules against current StateDefinitions rather than cascading
    the delete.
    """
    result = await session.execute(
        select(StateDefinition).where(
            StateDefinition.id == state_id,
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
        )
    )
    state_definition = result.scalar()
    if state_definition is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="State not found")

    await session.delete(state_definition)
    await session.commit()


@router.get("/{application_id}/states", response_model=list[StateDefinitionResponse])
async def list_state_definitions(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List StateDefinitions for an Application — drives the config UI's state-flow step."""
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(StateDefinition)
        .where(
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
        )
        .order_by(StateDefinition.id)
    )
    return result.scalars().all()


@router.post(
    "/{application_id}/transitions",
    response_model=TransitionRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_transition_rule(
    application_id: int,
    request: TransitionRuleCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add an allowed transition to an Application's state machine.
    condition_expr, if given, is validated up front (single clause, or
    multiple clauses joined uniformly by AND/OR — see
    app/services/transitions.py) so a malformed expression 400s here instead
    of crashing the first time an instance actually reaches this rule.
    """
    await _get_application_or_404(session, application_id, tenant_id)

    if request.condition_expr is not None:
        try:
            validate_condition_expr(request.condition_expr)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    transition_rule = TransitionRule(
        tenant_id=tenant_id,
        application_id=application_id,
        from_state=request.from_state,
        to_state=request.to_state,
        condition_expr=request.condition_expr,
        requires_approval=request.requires_approval,
        approver_role=request.approver_role,
    )
    session.add(transition_rule)
    await session.commit()
    await session.refresh(transition_rule)

    return transition_rule


@router.patch("/{application_id}/transitions/{transition_id}", response_model=TransitionRuleResponse)
async def update_transition_rule(
    application_id: int,
    transition_id: int,
    request: TransitionRuleUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Edit an existing transition — e.g. adjusting a condition after seeing
    how the workflow actually behaves, or toggling approval gating.
    """
    result = await session.execute(
        select(TransitionRule).where(
            TransitionRule.id == transition_id,
            TransitionRule.application_id == application_id,
            TransitionRule.tenant_id == tenant_id,
        )
    )
    transition_rule = result.scalar()
    if transition_rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transition not found")

    updates = request.model_dump(exclude_unset=True)

    if "condition_expr" in updates and updates["condition_expr"] is not None:
        try:
            validate_condition_expr(updates["condition_expr"])
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    for key, value in updates.items():
        setattr(transition_rule, key, value)

    if transition_rule.requires_approval and not transition_rule.approver_role:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="approver_role is required when requires_approval is set",
        )

    await session.commit()
    await session.refresh(transition_rule)

    return transition_rule


@router.get("/{application_id}/transitions", response_model=list[TransitionRuleResponse])
async def list_transition_rules(
    application_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List TransitionRules for an Application — drives the config UI's state-flow step."""
    await _get_application_or_404(session, application_id, tenant_id)

    result = await session.execute(
        select(TransitionRule).where(
            TransitionRule.application_id == application_id,
            TransitionRule.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.delete(
    "/{application_id}/transitions/{transition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_transition_rule(
    application_id: int,
    transition_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Delete a transition rule. Blocked (409) if any Approval row already
    references it — that's real approve/reject history for an instance, not
    disposable config, so it can't be silently cascade-deleted (Approval is
    an audit record, see its model docstring) or allowed to hit the DB's raw
    foreign-key error.
    """
    result = await session.execute(
        select(TransitionRule).where(
            TransitionRule.id == transition_id,
            TransitionRule.application_id == application_id,
            TransitionRule.tenant_id == tenant_id,
        )
    )
    transition_rule = result.scalar()
    if transition_rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transition not found")

    approval_count = (
        await session.execute(
            select(func.count(Approval.id)).where(Approval.transition_rule_id == transition_id)
        )
    ).scalar_one()
    if approval_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Can't delete — {approval_count} approval/rejection record(s) reference this "
                "transition. Deleting a state to soft-invalidate this rule doesn't have this "
                "restriction; only a direct transition delete does."
            ),
        )

    await session.delete(transition_rule)
    await session.commit()
