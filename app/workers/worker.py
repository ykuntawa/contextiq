"""Arq worker — Redis-backed async task queue (see CLAUDE.md: Arq, not Celery)."""
import logging
from dataclasses import dataclass
from datetime import datetime, time

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import func, select

from app.config import settings
from app.connectors.writer import get_connector_writer
from app.db import async_session_factory
from app.llm.protocol import LLMProviderError
from app.models import (
    ApplicationInstance,
    Connector,
    ContextObject,
    ExternalWriteAttempt,
    ExtractedField,
    Insight,
    InsightResolutionTrigger,
    InstanceCreationTrigger,
    LLMUsageRecord,
    ReasoningCheckAttempt,
    ReasoningJobRun,
    Relationship,
    StateDefinition,
    Tenant,
    TenantLLMConfig,
)
from app.services.context_objects import get_source_record_for_context_object, sample_context_object_records
from app.services.duplicate_detection import check_for_exact_duplicate, check_for_near_duplicate
from app.services.embedding import embed_application_document
from app.services.extraction import run_extraction
from app.services.instance_transitions import (
    auto_advance_instance,
    create_instance_with_fields,
    get_matching_creation_triggers,
)
from app.services.reasoning import estimate_check_tokens, generate_verified_insight
from app.services.reasoning_schedule import get_or_default_schedule

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("contextiq.worker")


async def noop_job(ctx):
    """Placeholder scheduled job — proves the worker + cron wiring fires on schedule."""
    logger.info("noop_job fired")


async def extract_instance_fields_job(ctx, application_id: int, instance_id: int, tenant_id: int):
    """
    Runs automatically after a document is uploaded to an ApplicationInstance
    (enqueued from upload_application_document via app/queue.py) — extracts
    every FieldDefinition's value and persists it as ExtractedField, so a
    document upload alone is enough to populate the instance's fields with
    no separate manual step. Opens its own DB session since worker jobs run
    in a separate process from the request that enqueued them.

    Auto-advances afterward too — the newly-extracted values may satisfy a
    non-gated transition's condition, and this is often the only place that
    ever happens for a document-driven instance (see auto_advance_instance).

    Also runs insight generation immediately for this one instance (see
    run_reasoning_for_new_instance) instead of leaving it to the next
    scheduled sweep — catching a new Invoice's overcharge is a lot weaker
    if it can sit unchecked for up to a day. Skipped for is_test instances,
    matching _candidate_records_for_reasoning's own exclusion of test data
    from real reasoning.

    Also checks for an exact-match duplicate against sibling instances of
    the same Application (see app/services/duplicate_detection.py) — a
    structurally different check from reasoning above (compares against
    the population of other instances, not a designated reference object).
    """
    async with async_session_factory() as session:
        try:
            run_result = await run_extraction(session, tenant_id, application_id, instance_id)
        except LLMProviderError as e:
            logger.warning(
                "extract_instance_fields_job: instance=%s LLM call failed: %s", instance_id, e
            )
            return

        instance = (
            await session.execute(
                select(ApplicationInstance).where(
                    ApplicationInstance.id == instance_id,
                    ApplicationInstance.tenant_id == tenant_id,
                )
            )
        ).scalar()
        if instance is not None:
            await auto_advance_instance(session, application_id, instance, tenant_id)
            await session.commit()

            # Same trigger check app/api/applications.py's _fire_creation_triggers
            # does after /advance and /approve — this is the other place a
            # governed state change settles (extraction-driven, not manual).
            # ctx["redis"] is Arq's own connection pool, handed to every job
            # automatically — the natural way for one job to enqueue another.
            triggers = await get_matching_creation_triggers(session, application_id, instance.state, tenant_id)
            for trigger in triggers:
                await ctx["redis"].enqueue_job(
                    "create_triggered_instance_job", trigger.id, instance.id, tenant_id
                )

            if not instance.is_test:
                await run_reasoning_for_new_instance(session, tenant_id, application_id, instance_id)
                exact_duplicate = await check_for_exact_duplicate(session, tenant_id, application_id, instance_id)
                if exact_duplicate is None:
                    await check_for_near_duplicate(session, tenant_id, application_id, instance_id)

    logger.info(
        "extract_instance_fields_job: instance=%s extracted %d field(s)",
        instance_id,
        len(run_result.fields),
    )


async def embed_document_job(ctx, application_document_id: int, tenant_id: int):
    """
    Runs automatically after a document is uploaded (enqueued alongside
    extract_instance_fields_job from upload_application_document) — chunks
    and embeds it for /ask's retrieval index. Independent of extraction:
    enqueued unconditionally, even when skip_extraction=True, since a
    document being searchable via /ask has nothing to do with whether its
    fields get structurally extracted. Never raises out of the job —
    embedding is best-effort background work (see embed_application_document's
    docstring for what makes it skip: no Ollama config, scanned PDF, etc.).
    """
    async with async_session_factory() as session:
        count = await embed_application_document(session, tenant_id, application_document_id)
    logger.info(
        "embed_document_job: document=%s wrote %d chunk(s)", application_document_id, count
    )


async def _execute_trigger_target(
    session,
    target_context_object_id: int,
    tenant_id: int,
    target_field_values: dict[str, str],
    is_test: bool,
    trigger_type: str,
    trigger_id: int,
    job_name: str,
) -> ApplicationInstance | None:
    """
    Shared execution for both trigger jobs, branching on the target Context
    Object's source_type (see InstanceCreationTrigger/InsightResolutionTrigger
    docstrings for what each means):

    - Application-backed: creates + auto-advances an ApplicationInstance,
      same as every trigger has always done. Returned to the caller so it
      can log the created instance's id.
    - Connector-backed: this is where a real write into an external system
      (a client's own NetSuite, say) would happen — a genuinely new,
      higher-risk capability (a real outbound API call, not an internal
      write) not implemented yet. Calls the (currently always-stub)
      ConnectorWriter and persists a visible ExternalWriteAttempt instead of
      silently no-oping — same "persisted, visible stub, not a real
      integration for now" reasoning already used for Notification's
      Slack/email stub. Returns None — there's no ApplicationInstance to
      auto-advance.

    Logs and returns None if the target Context Object itself can't be
    found, same "best-effort, don't crash a background job" posture every
    job in this file already has for a deleted/missing trigger.
    """
    target = await session.get(ContextObject, target_context_object_id)
    if target is None or target.tenant_id != tenant_id:
        logger.warning(
            "%s: target Context Object %s not found", job_name, target_context_object_id
        )
        return None

    if target.source_type == "connector":
        connector = await session.get(Connector, target.source_id)
        writer = get_connector_writer(connector.type if connector is not None else "unknown")
        result = await writer.create_record(target.source_object_type or "", target_field_values)

        attempt = ExternalWriteAttempt(
            tenant_id=tenant_id,
            target_context_object_id=target_context_object_id,
            trigger_type=trigger_type,
            trigger_id=trigger_id,
            payload=target_field_values,
            status=result.get("status", "stubbed"),
        )
        session.add(attempt)
        await session.commit()
        await session.refresh(attempt)

        logger.info(
            "%s: target Context Object %s (%s) is connector-backed — stubbed write recorded "
            "as external_write_attempt=%s, nothing real sent",
            job_name,
            target_context_object_id,
            target.name,
            attempt.id,
        )
        return None

    new_instance = await create_instance_with_fields(
        session, target.source_id, tenant_id, target_field_values, is_test=is_test
    )
    if new_instance is None:
        logger.warning(
            "%s: target application %s has no is_initial state, nothing created",
            job_name,
            target.source_id,
        )
        return None
    await session.commit()

    await auto_advance_instance(session, target.source_id, new_instance, tenant_id)
    await session.commit()
    return new_instance


async def create_triggered_instance_job(ctx, trigger_id: int, source_instance_id: int, tenant_id: int):
    """
    Runs automatically after a governed state change matches an
    InstanceCreationTrigger (enqueued from app/api/applications.py's
    _fire_creation_triggers, see that function for exactly which
    endpoints check for a match). Maps the triggering instance's own
    ExtractedFields onto the new instance per trigger.field_mapping, then
    auto-advances the new instance too — the same "settle into wherever
    the initial field values lead, don't sit idle waiting for a manual
    /advance" behavior every other instance gets on creation.

    Silently no-ops (logs and returns) if the trigger or source instance
    has since been deleted — same "best-effort, don't crash a background
    job over a race with an admin edit" posture as extract_instance_fields_job.
    """
    async with async_session_factory() as session:
        trigger = await session.get(InstanceCreationTrigger, trigger_id)
        if trigger is None or trigger.tenant_id != tenant_id:
            logger.warning("create_triggered_instance_job: trigger %s not found", trigger_id)
            return

        source_fields_result = await session.execute(
            select(ExtractedField).where(
                ExtractedField.application_instance_id == source_instance_id,
                ExtractedField.tenant_id == tenant_id,
            )
        )
        source_fields = {f.field_name: f.value for f in source_fields_result.scalars().all()}

        source_instance = await session.get(ApplicationInstance, source_instance_id)
        is_test = source_instance.is_test if source_instance is not None else False

        target_field_values = {
            target_field: source_fields[source_field]
            for target_field, source_field in trigger.field_mapping.items()
            if source_field in source_fields
        }

        new_instance = await _execute_trigger_target(
            session,
            trigger.target_context_object_id,
            tenant_id,
            target_field_values,
            is_test,
            "instance_creation",
            trigger_id,
            "create_triggered_instance_job",
        )
        if new_instance is None:
            return

    logger.info(
        "create_triggered_instance_job: trigger=%s source_instance=%s created instance=%s",
        trigger_id,
        source_instance_id,
        new_instance.id,
    )


def _resolve_insight_trigger_value(
    source_reference: str, source_fields: dict[str, str], insight: Insight
) -> str | None:
    """
    Resolve one InsightResolutionTrigger.field_mapping value — see that
    model's docstring for the fixed vocabulary. A plain field name looks
    up the triggering record's own fields (same as InstanceCreationTrigger);
    the "$"-prefixed forms pull from the Insight itself, since the whole
    point of an Insight-driven trigger is often a number nothing else
    already stored (e.g. a right-sized seat count came from the *related*
    object's real usage figure, not from the License record being acted on).
    """
    if source_reference == "$computation.result":
        return str(insight.computation["result"]) if insight.computation else None
    if source_reference == "$claim":
        return insight.claim
    if source_reference.startswith("$citations."):
        field_name = source_reference[len("$citations."):]
        for citation in insight.citations:
            if citation.get("field") == field_name:
                return citation.get("value")
        return None
    return source_fields.get(source_reference)


async def create_insight_triggered_instance_job(ctx, trigger_id: int, insight_id: int, tenant_id: int):
    """
    Runs automatically after an Insight is resolved and matches an
    InsightResolutionTrigger (enqueued from PATCH /insights/{id}/resolve —
    only for status="resolved", never "disputed", see that endpoint).
    Resolves each field_mapping value via _resolve_insight_trigger_value,
    creates the new instance, and auto-advances it — same shape as
    create_triggered_instance_job, just triggered by a stakeholder
    confirming a finding instead of a state change.
    """
    async with async_session_factory() as session:
        trigger = await session.get(InsightResolutionTrigger, trigger_id)
        if trigger is None or trigger.tenant_id != tenant_id:
            logger.warning("create_insight_triggered_instance_job: trigger %s not found", trigger_id)
            return

        insight = await session.get(Insight, insight_id)
        if insight is None:
            logger.warning("create_insight_triggered_instance_job: insight %s not found", insight_id)
            return

        source = await session.get(ContextObject, insight.context_object_id)
        if source is None:
            logger.warning(
                "create_insight_triggered_instance_job: source Context Object for insight %s not found", insight_id
            )
            return

        instance_id = int(insight.source_record_id) if source.source_type == "application" else None
        record_id = insight.source_record_id if source.source_type == "connector" else None
        source_fields = await get_source_record_for_context_object(
            session, source, tenant_id, instance_id, record_id
        ) or {}

        target_field_values = {}
        for target_field, source_reference in trigger.field_mapping.items():
            value = _resolve_insight_trigger_value(source_reference, source_fields, insight)
            if value is not None:
                target_field_values[target_field] = value

        new_instance = await _execute_trigger_target(
            session,
            trigger.target_context_object_id,
            tenant_id,
            target_field_values,
            False,
            "insight_resolution",
            trigger_id,
            "create_insight_triggered_instance_job",
        )
        if new_instance is None:
            return

    logger.info(
        "create_insight_triggered_instance_job: trigger=%s insight=%s created instance=%s",
        trigger_id,
        insight_id,
        new_instance.id,
    )


async def _candidate_records_for_reasoning(
    session, source: ContextObject, tenant_id: int
) -> list[tuple[int | None, str | None]]:
    """
    Which real records of `source` are worth sweeping for reasoning right
    now, as (instance_id, record_id) pairs matching
    generate_verified_insight's own instance_id/record_id split.

    Application-backed: every non-test instance NOT in one of the
    Application's terminal states (see StateDefinition.is_terminal) — a
    Terminated/Rejected contract has nothing left to reason about, so
    there's no reason to keep re-checking it nightly forever.

    Connector-backed: every record sample_context_object_records returns
    (fixture-backed today, so no volume concern) — reuses the same
    `_record_id` identity metadata the Admin UI's record picker relies on.
    """
    if source.source_type == "application":
        terminal_states = set(
            (
                await session.execute(
                    select(StateDefinition.name).where(
                        StateDefinition.application_id == source.source_id,
                        StateDefinition.is_terminal.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        query = select(ApplicationInstance.id).where(
            ApplicationInstance.application_id == source.source_id,
            ApplicationInstance.tenant_id == tenant_id,
            ApplicationInstance.is_test.is_(False),
        )
        if terminal_states:
            query = query.where(ApplicationInstance.state.notin_(terminal_states))
        result = await session.execute(query)
        return [(instance_id, None) for instance_id in result.scalars().all()]

    if source.source_type == "connector":
        records = await sample_context_object_records(session, source)
        return [(None, r["_record_id"]) for r in records if r.get("_record_id")]

    return []


async def _data_changed_at(session, instance_id: int | None) -> datetime | None:
    """
    When this record's underlying data last actually changed, or None if
    there's no way to know — the signal _already_checked_and_unchanged
    compares a prior check's timestamp against.

    Application-backed (instance_id set): the most recent
    ExtractedField.created_at for the instance. Extraction always
    deletes and re-inserts every field together (see
    app/services/extraction.py), so this timestamp reliably jumps forward
    exactly when — and only when — the instance was genuinely
    re-extracted (a new/replacement document upload), not on every touch.

    Connector-backed (instance_id is None): always None — this POC has no
    live connector that could signal a fixture record changed (see
    CLAUDE.md: flag before adding a real integration). Returning None here
    means _already_checked_and_unchanged treats "checked once" as
    permanent for these, which is the honest behavior given no real
    change-detection exists yet, not a bug to route around.
    """
    if instance_id is None:
        return None
    result = await session.execute(
        select(func.max(ExtractedField.created_at)).where(
            ExtractedField.application_instance_id == instance_id
        )
    )
    return result.scalar()


async def _already_checked_and_unchanged(
    session,
    tenant_id: int,
    context_object_id: int,
    relationship_id: int | None,
    source_record_id: str,
    instance_id: int | None,
) -> bool:
    """
    True if this exact (context_object, relationship-or-self, record)
    triple was already checked — created or rejected, either way — and
    nothing about the record's data has changed since. This is the actual
    "run once" guarantee (user request 2026-08-20: a sweep re-asking the
    same question against the same unchanged data can only ever get the
    same answer, so don't): a rejected check doesn't get retried every
    sweep forever, and — a deliberate reversal of an earlier decision this
    session — a *resolved* Insight doesn't get silently re-flagged either
    just because a human acknowledged it. Both now wait for the data
    itself to change, not for a sweep to happen to run again.

    Uses generate_verified_insight's own error handling as the boundary:
    an LLMProviderError never reaches this table at all (see
    _record_check_attempt) — an infra failure isn't a settled answer, so
    it isn't "already checked."
    """
    attempt = (
        await session.execute(
            select(ReasoningCheckAttempt).where(
                ReasoningCheckAttempt.tenant_id == tenant_id,
                ReasoningCheckAttempt.context_object_id == context_object_id,
                ReasoningCheckAttempt.relationship_id == relationship_id,
                ReasoningCheckAttempt.source_record_id == source_record_id,
            )
        )
    ).scalar()
    if attempt is None:
        return False

    changed_at = await _data_changed_at(session, instance_id)
    if changed_at is None:
        return True
    return changed_at <= attempt.checked_at


async def _record_check_attempt(
    session,
    tenant_id: int,
    context_object_id: int,
    relationship_id: int | None,
    source_record_id: str,
    outcome: str,
) -> None:
    """Upserts the (context_object, relationship-or-self, record) triple's ReasoningCheckAttempt row — select-then-insert-or-update, not a DB-level unique constraint (see the model's docstring for why)."""
    attempt = (
        await session.execute(
            select(ReasoningCheckAttempt).where(
                ReasoningCheckAttempt.tenant_id == tenant_id,
                ReasoningCheckAttempt.context_object_id == context_object_id,
                ReasoningCheckAttempt.relationship_id == relationship_id,
                ReasoningCheckAttempt.source_record_id == source_record_id,
            )
        )
    ).scalar()
    if attempt is None:
        attempt = ReasoningCheckAttempt(
            tenant_id=tenant_id,
            context_object_id=context_object_id,
            relationship_id=relationship_id,
            source_record_id=source_record_id,
            outcome=outcome,
        )
        session.add(attempt)
    else:
        attempt.checked_at = datetime.utcnow()
        attempt.outcome = outcome
    await session.commit()


async def _reasoning_checks_for_source(
    session, tenant_id: int, source: ContextObject
) -> list[Relationship | None]:
    """
    Every check configured for this one Context Object as a *source*: its
    confirmed Relationships with reasoning_prompt set, plus a trailing
    `None` entry if self_reasoning_prompt is set (None means the self-check
    path — see generate_verified_insight).

    A Context Object that's only ever the *target* of another's
    relationship (e.g. Purchase_Order, Support_Case — CLAUDE.md's
    reference-agnostic design: Invoice checks against them, they don't
    check against anything themselves) naturally returns an empty list
    here, since it never appears as Relationship.context_object_id.
    That's correct, not a gap: no configured check means nothing should
    run for its own instance/record changes, whether triggered by the
    scheduled sweep or immediately after extraction.
    """
    rel_result = await session.execute(
        select(Relationship).where(
            Relationship.context_object_id == source.id,
            Relationship.tenant_id == tenant_id,
            Relationship.confirmed_at.isnot(None),
            Relationship.reasoning_prompt.isnot(None),
        )
    )
    checks: list[Relationship | None] = list(rel_result.scalars().all())
    if source.self_reasoning_prompt:
        checks.append(None)
    return checks


async def _append_run_log(session, run_id: int, entry: dict) -> None:
    """
    Appends one timestamped entry to a ReasoningJobRun's log and commits
    immediately, so a details view can show live progress on a still-
    "running" row instead of only a final summary once everything's done.

    `entry` is the structured breakdown built by _check_one_record — see
    that function for the exact keys (status/check_label/ai_said/
    we_verified/why_it_failed/evidence/detail/message). Stored as-is
    (plus `at`); a flexible JSON column, not a fixed schema, so which keys
    are present varies by outcome (a verified Insight has no
    why_it_failed, an infra failure has no ai_said, etc.) — the Admin UI
    renders whichever hierarchy the entry actually has.

    Re-fetches the row fresh by id via session.get() rather than mutating
    an object reference held from earlier in the sweep — safe regardless
    of what else happened to the session in between (an expired object
    from an unrelated rollback elsewhere would raise MissingGreenlet on a
    bare attribute touch; a fresh awaited get() never has that problem —
    see _finish_run's docstring for the specific bug this pattern avoids).
    Silently no-ops if the run was somehow deleted mid-sweep.
    """
    run = await session.get(ReasoningJobRun, run_id)
    if run is None:
        return
    run.log = [*run.log, {"at": datetime.utcnow().isoformat(), **entry}]
    await session.commit()


async def _check_one_record(
    session,
    tenant_id: int,
    source: ContextObject,
    relationship: Relationship | None,
    instance_id: int | None,
    record_id: str | None,
    run_id: int,
) -> tuple[int, int]:
    """
    Runs generate_verified_insight for exactly one (context_object,
    relationship-or-self, record) combination, logging the outcome to both
    server logs and the given run's log. Returns (checked, created) —
    (0, 0) when skipped because this triple was already checked and its
    data hasn't changed since (see _already_checked_and_unchanged) —
    nothing was actually attempted, so it doesn't count as "checked".

    Deliberately does *not* also gate on "does an open Insight already
    exist" — that used to be an unconditional block (the stale-Insight
    gap found live 2026-08-20: a genuine data change couldn't get
    re-checked until a human resolved the old, now-stale Insight first).
    generate_verified_insight itself now supersedes a stale open Insight
    when a fresh, verified check replaces it — see
    app/services/reasoning.py's _supersede_stale_open_insight.

    Shared by the full tenant sweep (_run_scheduled_reasoning_for_tenant)
    and the immediate per-instance trigger (run_reasoning_for_new_instance)
    so the two entry points can never drift in behavior or logging.

    Caught per-record, not per-caller: an LLM hiccup (e.g. a local Ollama
    connection blip) on one record must not abort whatever loop is calling
    this — see _run_scheduled_reasoning_for_tenant's history for why this
    granularity matters. No session.rollback() on that failure path either
    — nothing is written before generate_insight_draft's LLM call succeeds,
    so there's nothing to undo, and rollback would expire every ORM object
    the caller's loop still needs (source included), raising
    sqlalchemy.exc.MissingGreenlet the next time a plain attribute like
    source.id is touched outside an awaited context. Both caught live
    during this feature's first real sweep.
    """
    source_record_id = str(instance_id if instance_id is not None else record_id)
    relationship_id = relationship.id if relationship is not None else None
    check_label = (
        f"{source.name} against {relationship.related_object_name} (record {source_record_id})"
        if relationship
        else f"{source.name}'s own data (record {source_record_id})"
    )

    if await _already_checked_and_unchanged(
        session, tenant_id, source.id, relationship_id, source_record_id, instance_id
    ):
        return 0, 0

    try:
        result = await generate_verified_insight(
            session, tenant_id, source, relationship, instance_id, record_id
        )
    except LLMProviderError as e:
        logger.warning(
            "reasoning check: context_object=%s relationship=%s record=%s LLM call failed, skipping: %s",
            source.id, relationship_id, source_record_id, e,
        )
        await _append_run_log(session, run_id, {
            "status": "error",
            "check_label": check_label,
            "message": "Couldn't reach the AI, skipped",
            "detail": str(e),
        })
        return 1, 0

    if result.insight is not None:
        logger.info(
            "reasoning check: context_object=%s relationship=%s record=%s -> insight=%s",
            source.id, relationship_id, source_record_id, result.insight.id,
        )
        await _append_run_log(session, run_id, {
            "status": "created",
            "check_label": check_label,
            "message": result.insight.claim,
            "severity": result.insight.severity,
            "insight_id": result.insight.id,
            "evidence": [f"{c['source']}.{c['field']} = {c['value']}" for c in result.insight.citations],
        })
        await _record_check_attempt(session, tenant_id, source.id, relationship_id, source_record_id, "created")
        return 1, 1

    if result.reason in ("no_reasoning_prompt", "unconfirmed_relationship", "no_llm_provider"):
        return 0, 0

    logger.info(
        "reasoning check: context_object=%s relationship=%s record=%s rejected: %s",
        source.id, relationship_id, source_record_id, result.reason,
    )
    v = result.verification
    draft_citations = (result.draft or {}).get("citations", [])
    await _append_run_log(session, run_id, {
        "status": "rejected",
        "check_label": check_label,
        "category_label": v.category_label if v else "Verification failed",
        "ai_said": v.ai_said if v else None,
        "we_verified": v.we_verified if v else None,
        "why_it_failed": v.why_it_failed if v else "The AI's answer didn't pass a fact-check.",
        "evidence": [f"{c['source']}.{c['field']} = {c['value']}" for c in draft_citations],
        "detail": result.reason,
    })
    await _record_check_attempt(session, tenant_id, source.id, relationship_id, source_record_id, "rejected")
    return 1, 0


async def _all_reasoning_checks_for_tenant(session, tenant_id: int) -> list[tuple[ContextObject, Relationship | None]]:
    """
    Every check configured across this whole tenant: every confirmed
    Relationship with reasoning_prompt set, plus every Context Object with
    self_reasoning_prompt set. Shared by the real sweep
    (_run_scheduled_reasoning_for_tenant) and the dry-run cost preview
    (estimate_reasoning_sweep) so the two can never disagree about what
    "the next sweep" actually covers.
    """
    rel_result = await session.execute(
        select(Relationship, ContextObject)
        .join(ContextObject, Relationship.context_object_id == ContextObject.id)
        .where(
            Relationship.tenant_id == tenant_id,
            Relationship.confirmed_at.isnot(None),
            Relationship.reasoning_prompt.isnot(None),
        )
    )
    checks: list[tuple[ContextObject, Relationship | None]] = [
        (source, relationship) for relationship, source in rel_result.all()
    ]

    self_result = await session.execute(
        select(ContextObject).where(
            ContextObject.tenant_id == tenant_id,
            ContextObject.self_reasoning_prompt.isnot(None),
        )
    )
    checks += [(source, None) for source in self_result.scalars().all()]
    return checks


async def _run_scheduled_reasoning_for_tenant(session, tenant_id: int, run_id: int) -> tuple[int, int]:
    """
    One tenant's sweep: every check _all_reasoning_checks_for_tenant
    returns, each checked against its own candidate records via
    _check_one_record — the same pipeline generate_insight_endpoint/
    generate_self_insight_endpoint use for a manual call, just driven on a
    schedule (or a manual "Run now") instead of a click. Returns (checked,
    created), accumulated across every candidate _check_one_record
    actually attempted.
    """
    checked = 0
    created = 0

    for source, relationship in await _all_reasoning_checks_for_tenant(session, tenant_id):
        for instance_id, record_id in await _candidate_records_for_reasoning(session, source, tenant_id):
            c, cr = await _check_one_record(session, tenant_id, source, relationship, instance_id, record_id, run_id)
            checked += c
            created += cr

    return checked, created


_OUTPUT_TOKEN_CAP_BY_PROVIDER = {
    # Fallback only — used when the tenant hasn't set TenantLLMConfig.max_output_tokens.
    # Mirrors each provider's own _DEFAULT_MAX_OUTPUT_TOKENS constant, kept
    # here as plain data rather than importing those modules' internals,
    # since this is only used to describe the number to a human, not to
    # enforce it (the real enforcement is in app/llm/ollama.py and
    # app/llm/anthropic.py, reading the same TenantLLMConfig row).
    "ollama": 2000,
    "anthropic": 1536,
}


@dataclass
class ReasoningSweepEstimate:
    """
    A preview of what the next sweep for this tenant would actually do,
    computed without calling an LLM at all — how many checks are
    currently pending (same dedup gates a real sweep uses), the total
    estimated input size across them, the worst-case output ceiling per
    check (this tenant's configured TenantLLMConfig.max_output_tokens, or
    the provider default if unset), and — new — a *typical* output size
    computed from this tenant's own real past insight-generation calls.

    Deliberately not a prediction of real total cost: `estimated_input_tokens`
    is a rough chars/4 heuristic (see estimate_check_tokens), and
    `max_output_tokens_per_check` is a ceiling a real call could hit, not
    what it typically will. `typical_output_tokens_per_check` is real
    historical data (the average of this tenant's own actual
    LLMUsageRecord.output_tokens for purpose="insight_generation") — a
    genuine approximation, not a ceiling — but still only as good as
    whatever history exists; None until this tenant has run at least one
    real check.
    """
    pending_checks: int
    estimated_input_tokens: int
    max_output_tokens_per_check: int | None
    typical_output_tokens_per_check: int | None


async def estimate_reasoning_sweep(session, tenant_id: int) -> ReasoningSweepEstimate:
    """
    Dry-run cost preview for the Admin UI (see GET /reasoning-job/estimate)
    — every check the next real sweep would attempt (identical dedup gate:
    _already_checked_and_unchanged), but stopping short of the LLM call
    itself. Shown so an Admin can see roughly what triggering "Run now"
    will cost before actually doing it.
    """
    pending_checks = 0
    estimated_input_tokens = 0

    for source, relationship in await _all_reasoning_checks_for_tenant(session, tenant_id):
        for instance_id, record_id in await _candidate_records_for_reasoning(session, source, tenant_id):
            relationship_id = relationship.id if relationship is not None else None
            source_record_id = str(instance_id if instance_id is not None else record_id)
            if await _already_checked_and_unchanged(
                session, tenant_id, source.id, relationship_id, source_record_id, instance_id
            ):
                continue

            tokens = await estimate_check_tokens(session, tenant_id, source, relationship, instance_id, record_id)
            if tokens is None:
                continue
            pending_checks += 1
            estimated_input_tokens += tokens

    llm_config = (
        await session.execute(select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id))
    ).scalar()
    max_output = None
    if llm_config is not None:
        max_output = llm_config.max_output_tokens or _OUTPUT_TOKEN_CAP_BY_PROVIDER.get(llm_config.provider)

    typical_output = (
        await session.execute(
            select(func.avg(LLMUsageRecord.output_tokens)).where(
                LLMUsageRecord.tenant_id == tenant_id,
                LLMUsageRecord.purpose == "insight_generation",
            )
        )
    ).scalar()

    return ReasoningSweepEstimate(
        pending_checks=pending_checks,
        estimated_input_tokens=estimated_input_tokens,
        max_output_tokens_per_check=max_output,
        typical_output_tokens_per_check=round(typical_output) if typical_output is not None else None,
    )


_SCHEDULE_BUCKET_MINUTES = 15


def _minute_bucket(minute: int) -> int:
    """Which 15-minute bucket a minute-of-hour falls in — the granularity WorkerSettings.cron_jobs actually fires at."""
    return minute - (minute % _SCHEDULE_BUCKET_MINUTES)


async def _already_ran_today(session, tenant_id: int, trigger: str) -> bool:
    """True if a ReasoningJobRun with this trigger already started today (UTC) for this tenant."""
    start_of_day = datetime.combine(datetime.utcnow().date(), time.min)
    result = await session.execute(
        select(ReasoningJobRun.id)
        .where(
            ReasoningJobRun.tenant_id == tenant_id,
            ReasoningJobRun.trigger == trigger,
            ReasoningJobRun.started_at >= start_of_day,
        )
        .limit(1)
    )
    return result.scalar() is not None


async def _is_schedule_due(session, tenant_id: int, now: datetime) -> bool:
    """
    Whether the scheduled (cron-driven) sweep should actually run for this
    tenant right now: enabled, current UTC time falls in the same 15-minute
    bucket as the configured hour/minute, and a scheduled run hasn't
    already happened today (a manual "Run now" never blocks or is blocked
    by this — see run_reasoning_now_job).
    """
    schedule = await get_or_default_schedule(session, tenant_id)
    if not schedule.enabled:
        return False
    if now.hour != schedule.hour or _minute_bucket(now.minute) != _minute_bucket(schedule.minute):
        return False
    return not await _already_ran_today(session, tenant_id, "scheduled")


async def _start_run(session, tenant_id: int, trigger: str) -> int:
    """
    Creates and commits a ReasoningJobRun immediately, status="running" —
    before any candidate has been checked — so it's visible in the Admin
    UI's history the instant a sweep starts, not only once it finishes.
    Returns just the id: every caller re-fetches by id when it needs the
    row again (see _finish_run/_append_run_log), never holds onto this
    object across the sweep itself.
    """
    run = ReasoningJobRun(tenant_id=tenant_id, trigger=trigger, status="running", log=[])
    session.add(run)
    await session.commit()
    await session.refresh(run)
    return run.id


async def _finish_run(
    session, run_id: int, status: str, checked: int, created: int, error_summary: str | None = None
) -> ReasoningJobRun | None:
    """
    Marks a ReasoningJobRun finished — re-fetched fresh by id via
    session.get() rather than reusing an object reference held from
    _start_run, since the sweep in between may have rolled back the
    session (an exception path does exactly that): mutating a stale
    reference after a rollback risks the same MissingGreenlet trap
    _append_run_log's docstring describes. Because the row was already
    committed as "running" in _start_run (a real, separate transaction),
    this is always a genuine UPDATE against a row that really exists —
    unlike an earlier version of this function that built+inserted the
    row only at the very end and risked committing on top of an insert
    that autoflush-then-rollback had already silently discarded.
    """
    run = await session.get(ReasoningJobRun, run_id)
    if run is None:
        return None
    run.status = status
    run.candidates_checked = checked
    run.insights_created = created
    run.insights_rejected = checked - created
    run.error_summary = error_summary
    run.finished_at = datetime.utcnow()
    await session.commit()
    await session.refresh(run)
    return run


async def _execute_tenant_sweep(session, tenant_id: int, trigger: str) -> ReasoningJobRun:
    """
    Creates a "running" ReasoningJobRun, runs
    _run_scheduled_reasoning_for_tenant for this tenant, and finishes the
    same row regardless of outcome — the Admin UI's execution history is
    built entirely from these rows, so a failed sweep needs a visible row
    (status="failed", error_summary set) just as much as a successful one
    does, not just a server log line.

    Per-record failures are already handled inside
    _run_scheduled_reasoning_for_tenant — the try/except here only guards
    against something unexpected escaping that loop entirely (e.g. a DB
    error), turning it into a recorded, non-fatal "failed" row instead of
    an unhandled exception that would also abort every other tenant's
    sweep in the same cron tick.
    """
    run_id = await _start_run(session, tenant_id, trigger)

    try:
        checked, created = await _run_scheduled_reasoning_for_tenant(session, tenant_id, run_id)
        run = await _finish_run(session, run_id, "completed", checked, created)
    except Exception as e:
        await session.rollback()
        logger.exception("reasoning sweep failed: tenant=%s trigger=%s", tenant_id, trigger)
        run = await _finish_run(session, run_id, "failed", 0, 0, error_summary=str(e))

    return run


async def run_scheduled_reasoning_job(ctx):
    """
    Runs the real Insight pipeline automatically instead of only via a
    manual generate-insight/generate-self-insight call (TASKS.md Section
    4). Fires every 15 minutes (see WorkerSettings.cron_jobs) and, for
    each tenant, checks _is_schedule_due against that tenant's own
    TenantReasoningSchedule (Admin-editable) before actually sweeping —
    this tighter tick plus a per-tenant self-check is what lets the
    schedule be configurable data instead of a fixed time baked into
    arq's own cron registration (see TenantReasoningSchedule's docstring).
    """
    async with async_session_factory() as session:
        tenant_ids = (await session.execute(select(Tenant.id))).scalars().all()
        now = datetime.utcnow()
        ran = 0
        for tenant_id in tenant_ids:
            if not await _is_schedule_due(session, tenant_id, now):
                continue
            ran += 1
            run = await _execute_tenant_sweep(session, tenant_id, "scheduled")
            logger.info(
                "run_scheduled_reasoning_job: tenant=%s checked=%d created=%d status=%s",
                tenant_id, run.candidates_checked, run.insights_created, run.status,
            )

    logger.info("run_scheduled_reasoning_job: ran for %d of %d tenant(s)", ran, len(tenant_ids))


async def run_reasoning_now_job(ctx, tenant_id: int):
    """
    Enqueued by the Admin UI's "Run now" button (POST .../reasoning-job/run-now
    in app/api/reasoning_jobs.py) — runs the exact same sweep for one
    tenant immediately, ignoring TenantReasoningSchedule's enabled flag and
    time-of-day entirely, and independent of whether a scheduled run
    already happened today (recorded with trigger="manual", so it never
    collides with _already_ran_today's "scheduled" check).
    """
    async with async_session_factory() as session:
        run = await _execute_tenant_sweep(session, tenant_id, "manual")
    logger.info(
        "run_reasoning_now_job: tenant=%s checked=%d created=%d status=%s",
        tenant_id, run.candidates_checked, run.insights_created, run.status,
    )


async def run_reasoning_for_new_instance(
    session, tenant_id: int, application_id: int, instance_id: int
) -> ReasoningJobRun | None:
    """
    Runs insight generation immediately for one just-extracted
    ApplicationInstance — called from extract_instance_fields_job right
    after extraction/auto-advance finish, instead of waiting for the next
    scheduled sweep (user request: a new Invoice's overcharge should be
    caught right away, not up to a day later).

    Scoped to exactly one Context Object (whichever one this Application
    backs) and exactly one instance — never every Context Object, never
    every instance elsewhere in the system. Returns None (no
    ReasoningJobRun created at all) when either:
    - this Application doesn't back a Context Object at all, or
    - it does, but has no reasoning_prompt/self_reasoning_prompt
      configured anywhere (_reasoning_checks_for_source returns empty) —
      the same "a target-only Context Object correctly does nothing" gate
      _run_scheduled_reasoning_for_tenant already has, just checked before
      creating a run row instead of after. A Context Object that only
      ever gets *referenced* by another's relationship (e.g.
      Purchase_Order, Support_Case) would otherwise show a trivial
      "0 checked" row every single time one of its own instances changes,
      which is noise, not information — nothing was ever going to run for
      it, by design, so no row is the honest representation.

    Shares the session with the caller (extract_instance_fields_job) —
    this runs inline within that job, not as a separately enqueued arq
    job, so a slow LLM call here is accounted for as part of the same
    unit of work rather than a detached, harder-to-trace background task.
    """
    source = (
        await session.execute(
            select(ContextObject).where(
                ContextObject.tenant_id == tenant_id,
                ContextObject.source_type == "application",
                ContextObject.source_id == application_id,
            )
        )
    ).scalar()
    if source is None:
        return None

    checks = await _reasoning_checks_for_source(session, tenant_id, source)
    if not checks:
        return None

    run_id = await _start_run(session, tenant_id, "extraction")

    try:
        checked = created = 0
        for relationship in checks:
            c, cr = await _check_one_record(session, tenant_id, source, relationship, instance_id, None, run_id)
            checked += c
            created += cr
        run = await _finish_run(session, run_id, "completed", checked, created)
    except Exception as e:
        await session.rollback()
        logger.exception(
            "run_reasoning_for_new_instance failed: tenant=%s application=%s instance=%s",
            tenant_id, application_id, instance_id,
        )
        run = await _finish_run(session, run_id, "failed", 0, 0, error_summary=str(e))

    logger.info(
        "run_reasoning_for_new_instance: tenant=%s application=%s instance=%s checked=%d created=%d status=%s",
        tenant_id, application_id, instance_id, run.candidates_checked, run.insights_created, run.status,
    )
    return run


class WorkerSettings:
    functions = [
        extract_instance_fields_job,
        embed_document_job,
        create_triggered_instance_job,
        create_insight_triggered_instance_job,
        run_reasoning_now_job,
    ]
    cron_jobs = [
        cron(noop_job, second=set(range(0, 60, 10))),
        # Fires every 15 minutes and self-checks each tenant's own
        # TenantReasoningSchedule (see run_scheduled_reasoning_job) — this
        # tick rate is what makes the Admin-editable hour/minute meaningful
        # at up to 15-minute resolution, not arq's own fixed schedule.
        cron(run_scheduled_reasoning_job, minute=set(range(0, 60, _SCHEDULE_BUCKET_MINUTES))),
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
