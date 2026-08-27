"""
DB-aware transition orchestration for ApplicationInstances — resolving the
pending TransitionRule against live data, and auto-applying non-gated ones.
Builds on the pure engine in app/services/transitions.py; shared between the
API layer (app/api/applications.py) and the background worker
(app/workers/worker.py), since both need to react to a state that just
became resolvable.
"""
from sqlalchemy import select

from app.db import AsyncSession
from app.models import (
    ApplicationInstance,
    ContextObject,
    ExtractedField,
    FieldDefinition,
    Insight,
    InsightResolutionTrigger,
    InstanceCreationTrigger,
    StateDefinition,
    TransitionRule,
)
from app.services.transitions import resolve_transition

_MAX_AUTO_ADVANCE_HOPS = 10
_BLOCKING_SEVERITY = "high"


async def create_instance_with_fields(
    session: AsyncSession,
    application_id: int,
    tenant_id: int,
    field_values: dict[str, str],
    is_test: bool = False,
) -> ApplicationInstance | None:
    """
    Create an instance in its Application's is_initial state, with
    field_values persisted as ExtractedField rows (confidence=1.0, same
    "directly supplied" convention as ApplicationInstanceCreate). Returns
    None if the Application has no is_initial StateDefinition configured.

    Worker-safe twin of POST /applications/{id}/instances's creation
    logic — deliberately doesn't raise HTTPException (a background job has
    no request to attach one to); callers outside the API layer (see
    app/workers/worker.py's create_triggered_instance_job) use this
    instead of the endpoint's own inline version.
    """
    initial_state_result = await session.execute(
        select(StateDefinition).where(
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
            StateDefinition.is_initial.is_(True),
        )
    )
    initial_state = initial_state_result.scalar()
    if initial_state is None:
        return None

    instance = ApplicationInstance(
        tenant_id=tenant_id,
        application_id=application_id,
        is_test=is_test,
        state=initial_state.name,
    )
    session.add(instance)
    await session.flush()

    if field_values:
        valid_field_names_result = await session.execute(
            select(FieldDefinition.field_name).where(
                FieldDefinition.application_id == application_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
        valid_field_names = set(valid_field_names_result.scalars().all())
        session.add_all(
            [
                ExtractedField(
                    tenant_id=tenant_id,
                    application_instance_id=instance.id,
                    field_name=field_name,
                    value=str(value),
                    confidence=1.0,
                )
                for field_name, value in field_values.items()
                if field_name in valid_field_names
            ]
        )
        await session.flush()

    return instance


async def get_matching_creation_triggers(
    session: AsyncSession, application_id: int, state_name: str, tenant_id: int
) -> list[InstanceCreationTrigger]:
    """Every InstanceCreationTrigger configured to fire when this Application's instance reaches state_name."""
    result = await session.execute(
        select(InstanceCreationTrigger).where(
            InstanceCreationTrigger.source_application_id == application_id,
            InstanceCreationTrigger.source_state_name == state_name,
            InstanceCreationTrigger.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


async def get_matching_insight_resolution_triggers(
    session: AsyncSession, context_object_id: int, tenant_id: int
) -> list[InsightResolutionTrigger]:
    """Every InsightResolutionTrigger configured to fire when an Insight from this Context Object is resolved."""
    result = await session.execute(
        select(InsightResolutionTrigger).where(
            InsightResolutionTrigger.source_context_object_id == context_object_id,
            InsightResolutionTrigger.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


async def get_blocking_insights(
    session: AsyncSession, application_id: int, instance_id: int, tenant_id: int
) -> list[Insight]:
    """
    Every open, high-severity Insight blocking this instance — the
    "a stakeholder must review this before the record can advance" gate
    (see TASKS.md Section 4: stakeholder routing). Looked up via the
    Context Object(s) wrapping this Application, since Insight.context_
    object_id references the Context Object, not the Application/instance
    directly — an instance can be blocked by an Insight generated against
    any Context Object built on top of it. Returns the full rows (not just
    a bool) so the frontend can show what's actually blocking, not just
    that something is.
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
        return []

    result = await session.execute(
        select(Insight).where(
            Insight.context_object_id.in_(context_object_ids),
            Insight.source_record_id == str(instance_id),
            Insight.status == "open",
            Insight.severity == _BLOCKING_SEVERITY,
            Insight.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


async def has_blocking_insight(
    session: AsyncSession, application_id: int, instance_id: int, tenant_id: int
) -> bool:
    """True if get_blocking_insights would return anything — see that function."""
    insights = await get_blocking_insights(session, application_id, instance_id, tenant_id)
    return len(insights) > 0


async def get_field_values(session: AsyncSession, instance_id: int, tenant_id: int) -> dict[str, str]:
    """Fetch an instance's ExtractedField values as {field_name: value}, for the transition engine."""
    result = await session.execute(
        select(ExtractedField).where(
            ExtractedField.application_instance_id == instance_id,
            ExtractedField.tenant_id == tenant_id,
        )
    )
    return {f.field_name: f.value for f in result.scalars().all()}


async def resolve_pending_transition(
    session: AsyncSession, application_id: int, instance: ApplicationInstance, tenant_id: int
) -> TransitionRule | None:
    """
    Determine the one TransitionRule that applies from the instance's current
    state, or None. Rules referencing a from_state/to_state that no longer
    exists in the Application's current StateDefinitions (the state was
    deleted) are excluded — soft-invalidated rather than hard-deleted, so
    they come back to life automatically if a state with the same name is
    re-added.
    """
    field_values = await get_field_values(session, instance.id, tenant_id)

    states_result = await session.execute(
        select(StateDefinition.name).where(
            StateDefinition.application_id == application_id,
            StateDefinition.tenant_id == tenant_id,
        )
    )
    valid_state_names = set(states_result.scalars().all())

    result = await session.execute(
        select(TransitionRule).where(
            TransitionRule.application_id == application_id,
            TransitionRule.tenant_id == tenant_id,
        )
    )
    transition_rules = [
        r
        for r in result.scalars().all()
        if r.from_state in valid_state_names and r.to_state in valid_state_names
    ]
    return resolve_transition(instance.state, field_values, transition_rules)


async def auto_advance_instance(
    session: AsyncSession, application_id: int, instance: ApplicationInstance, tenant_id: int
) -> bool:
    """
    Repeatedly resolve and apply non-gated transitions from the instance's
    current state until nothing more applies — a rule requiring approval, a
    dead end (no rule matches), or a terminal state with no outgoing rules.
    Called right after whatever changed the data a condition might depend on
    (instance creation with field_values, extraction completing) so
    unconditional transitions apply immediately instead of sitting there
    waiting for a manual /advance click. Returns True if the instance's
    state actually changed.

    Capped at _MAX_AUTO_ADVANCE_HOPS as a guard against a misconfigured
    cyclic graph looping forever — a real cycle is a config bug to fix, not
    something this should silently spin on.

    Also stops (without advancing) if the instance has an open, high-
    severity Insight — see has_blocking_insight. A stakeholder resolving or
    disputing that Insight is what re-opens this the next time something
    tries to advance the instance again.
    """
    advanced = False
    for _ in range(_MAX_AUTO_ADVANCE_HOPS):
        if await has_blocking_insight(session, application_id, instance.id, tenant_id):
            break
        rule = await resolve_pending_transition(session, application_id, instance, tenant_id)
        if rule is None or rule.requires_approval:
            break
        instance.state = rule.to_state
        advanced = True
    return advanced
