"""
Reasoning prompt testing — a scoped preview of Section 4's eventual LLM
reasoning call (see TASKS.md), used to test a Relationship.reasoning_prompt
against real resolved data before the full verified Insight pipeline
exists. No structured citations, no Python re-verification pass, nothing
persisted as an Insight — just "what does the model say" for tuning a
prompt while writing it, the same role `test_extraction` plays for
FieldDefinition.extraction_prompt.
"""
from dataclasses import dataclass

from sqlalchemy import select

from app.db import AsyncSession
from app.llm import get_llm_provider
from app.llm.pricing import estimate_cost_usd
from app.llm.protocol import InsightDraft
from app.models import ContextObject, Insight, LLMUsageRecord, Relationship, TenantLLMConfig
from app.services.context_objects import (
    UnconfirmedRelationshipError,
    assemble_context,
    get_context_object_attribute_descriptions,
    get_source_record_for_context_object,
    traverse_relationship,
)
from app.services.insight_verification import VerificationResult, verify_insight
from app.services.stakeholder_routing import route_stakeholders

_SYSTEM_PROMPT = (
    "You help check business records (contracts, purchase orders, invoices, "
    "and similar documents) against each other for discrepancies. You'll be "
    "given one record, a related record, and a specific instruction for what "
    "to check between them. Answer clearly and concisely, referencing the "
    "actual field values involved — don't guess at values that aren't given."
)

_INSIGHT_SYSTEM_PROMPT = (
    "You check business records (contracts, purchase orders, invoices, incidents, "
    "and similar documents) against each other for discrepancies. You'll be given "
    "one record, related records, and a specific instruction for what to check. "
    "Respond with a structured finding: a plain-language claim, a severity "
    "(high/medium/low), and citations — the exact field/value pairs from the "
    "records you were given that ground your claim. Never cite a value that "
    "wasn't actually shown to you. If your claim depends on a calculation, "
    "provide a computation using ONLY one of these operations: 'elapsed_hours' "
    "(hours between two ISO timestamps you cited), 'numeric_difference' "
    "(absolute difference between two numbers you cited), 'percentage_of' "
    "(first operand times second operand as a percentage). Computation operands "
    "must be the exact same string values as your own citations. If nothing "
    "needs calculating, use operation 'none' with empty operands and result 0. "
    "Each record you're given is labeled with its name in parentheses, e.g. "
    "'Record being checked (Invoice)' or 'Related record (Purchase_Order)' — "
    "when citing a field, set citation.source to that exact name (e.g. "
    "'Invoice', not 'the invoice' or 'record being checked')."
)


@dataclass
class PromptTestResult:
    answer: str
    input_tokens: int | None = None
    output_tokens: int | None = None


def _format_record(label: str, record: dict, descriptions: dict[str, str]) -> str:
    """
    descriptions (attribute_name -> what it means, from ContextObjectAttribute)
    gets woven in as `field (description): value` so the LLM sees semantic
    context instead of a bare field name — e.g. `priority (the incident's
    urgency level): High` instead of `priority: High`. Fields with no
    description (the common case for anything not curated via
    ContextObjectAttribute) render exactly as before.
    """
    lines = [f"{label}:"]
    for key, value in record.items():
        if key.startswith("_"):
            continue
        description = descriptions.get(key)
        if description:
            lines.append(f"  {key} ({description}): {value}")
        else:
            lines.append(f"  {key}: {value}")
    return "\n".join(lines)


def _format_additional_context(additional_context: dict[str, list[dict]], exclude: str) -> list[str]:
    """
    Format every *other* confirmed relationship's data as supplementary
    context — this is what lets a check that's nominally "about" one
    relationship (e.g. Invoice's link to Incident) still see data from a
    sibling relationship (e.g. Invoice's link to Vendor_Contract) in the
    same call, instead of being blind to it. Skips the relationship
    already shown as the primary related record, and any relationship that
    resolved to nothing.
    """
    parts = []
    for name, records in additional_context.items():
        if name == exclude or not records:
            continue
        for record in records:
            parts.append(_format_record(f"Additional context ({name})", record, {}))
    return parts


def build_user_prompt(
    related_object_name: str | None,
    reasoning_prompt: str,
    source_record: dict,
    related_records: list[dict],
    source_descriptions: dict[str, str],
    related_descriptions: dict[str, str],
    additional_context: dict[str, list[dict]] | None = None,
    source_name: str | None = None,
) -> str:
    """
    related_object_name/reasoning_prompt are plain values, not a
    Relationship object — deliberately decoupled so this same builder
    serves both a relationship-based check (Invoice vs. Purchase_Order)
    and a self-check (Software_License's own seat_count vs. seats_active,
    see ContextObject.self_reasoning_prompt): related_object_name=None
    means "no related record at all," not "unknown."
    """
    # Related/additional records are always labeled with their real
    # Context Object name (related_object_name) — the source record didn't
    # used to be, which left the LLM guessing its own label for citations
    # (it usually guessed something reasonable, but "usually" isn't good
    # enough when insight_verification.py and stakeholder routing both
    # match citation.source against real Context Object names). Passing
    # source_name closes that gap; still optional/backward-compatible for
    # callers (test_reasoning_prompt) that don't need citation matching.
    source_label = f"Record being checked ({source_name})" if source_name else "Record being checked"
    parts = [_format_record(source_label, source_record, source_descriptions)]
    if related_object_name is not None:
        if related_records:
            parts += [
                _format_record(f"Related record ({related_object_name})", r, related_descriptions)
                for r in related_records
            ]
        else:
            parts.append(f"No related {related_object_name} record was found to compare against.")
    if additional_context:
        parts += _format_additional_context(additional_context, exclude=related_object_name or "")
    parts.append(f"Instruction: {reasoning_prompt}")
    return "\n\n".join(parts)


async def test_reasoning_prompt(
    session: AsyncSession,
    tenant_id: int,
    application_id: int | None,
    application_instance_id: int | None,
    relationship: Relationship,
    source_record: dict,
    related_records: list[dict],
    source_descriptions: dict[str, str] | None = None,
    related_descriptions: dict[str, str] | None = None,
    additional_context: dict[str, list[dict]] | None = None,
) -> PromptTestResult:
    """
    Send relationship.reasoning_prompt + the source record + resolved
    related record(s) to the tenant's configured LLM, return its plain-text
    answer. If no TenantLLMConfig is set yet, returns a message saying so
    instead of a fake answer — there's nothing sensible to fake here, unlike
    extraction's canned fallback which fakes plausible field values.

    source_descriptions/related_descriptions (ContextObjectAttribute
    descriptions, keyed by attribute_name) are optional — omitted entirely
    when nothing's been curated, so this degrades to exactly the old
    behavior for any Context Object that hasn't set descriptions up yet.

    additional_context (from app/services/context_objects.py's
    assemble_context) is every *other* confirmed relationship's data on
    the same source object — this is what lets a check nominally about one
    relationship (e.g. Invoice→Incident) still see a sibling relationship's
    data (e.g. Invoice→Vendor_Contract's SLA terms) in the same call.

    application_id/application_instance_id are None when the owning
    Context Object is connector-backed (EP1) — there's no Application/
    ApplicationInstance to attach usage to in that case (see
    LLMUsageRecord docstring: usage is still tracked, just without those
    two FKs populated).
    """
    llm_config = (
        await session.execute(select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id))
    ).scalar()
    if llm_config is None:
        return PromptTestResult(
            answer="No LLM provider configured for this tenant yet — set one in Admin → Settings."
        )

    provider = get_llm_provider(llm_config)
    user_prompt = build_user_prompt(
        relationship.related_object_name,
        relationship.reasoning_prompt,
        source_record,
        related_records,
        source_descriptions or {},
        related_descriptions or {},
        additional_context,
    )
    result = await provider.answer_prompt(_SYSTEM_PROMPT, user_prompt)

    session.add(
        LLMUsageRecord(
            tenant_id=tenant_id,
            application_id=application_id,
            application_instance_id=application_instance_id,
            purpose="reasoning_prompt_test",
            provider=llm_config.provider,
            model=llm_config.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            estimated_cost_usd=estimate_cost_usd(llm_config.model, result.input_tokens, result.output_tokens),
        )
    )
    await session.commit()

    return PromptTestResult(answer=result.answer, input_tokens=result.input_tokens, output_tokens=result.output_tokens)


async def generate_insight_draft(
    session: AsyncSession,
    tenant_id: int,
    application_id: int | None,
    application_instance_id: int | None,
    related_object_name: str | None,
    reasoning_prompt: str,
    source_record: dict,
    related_records: list[dict],
    source_descriptions: dict[str, str] | None = None,
    related_descriptions: dict[str, str] | None = None,
    additional_context: dict[str, list[dict]] | None = None,
    source_name: str | None = None,
) -> InsightDraft | None:
    """
    The real Insight-generation call: same assembled context as
    test_reasoning_prompt, but forces structured, cited output instead of
    free text. Returns the raw, *unverified* draft plus token usage — see
    app/services/insight_verification.py for the independent re-check that
    decides whether this draft is actually trustworthy enough to persist as
    a real Insight. Returns None (not an error) when no LLM is configured,
    same convention as test_reasoning_prompt.

    Takes related_object_name/reasoning_prompt directly rather than a
    Relationship object — deliberately relationship-agnostic, so the same
    function generates both a relationship-based Insight (caller passes
    relationship.related_object_name/.reasoning_prompt, related_records
    non-empty) and a self-check Insight (caller passes
    related_object_name=None, reasoning_prompt=ContextObject.
    self_reasoning_prompt, related_records=[]) — this function has no
    opinion on where the prompt came from.

    purpose="insight_generation" on the LLMUsageRecord, deliberately
    distinct from test_reasoning_prompt's "reasoning_prompt_test" — real
    Insight generation and prompt-tuning scratch calls shouldn't be
    conflated when someone looks at cost by purpose later.
    """
    llm_config = (
        await session.execute(select(TenantLLMConfig).where(TenantLLMConfig.tenant_id == tenant_id))
    ).scalar()
    if llm_config is None:
        return None

    provider = get_llm_provider(llm_config)
    user_prompt = build_user_prompt(
        related_object_name,
        reasoning_prompt,
        source_record,
        related_records,
        source_descriptions or {},
        related_descriptions or {},
        additional_context,
        source_name,
    )
    draft = await provider.generate_insight(_INSIGHT_SYSTEM_PROMPT, user_prompt)

    session.add(
        LLMUsageRecord(
            tenant_id=tenant_id,
            application_id=application_id,
            application_instance_id=application_instance_id,
            purpose="insight_generation",
            provider=llm_config.provider,
            model=llm_config.model,
            input_tokens=draft.input_tokens,
            output_tokens=draft.output_tokens,
            estimated_cost_usd=estimate_cost_usd(llm_config.model, draft.input_tokens, draft.output_tokens),
        )
    )
    await session.commit()

    return draft


@dataclass
class InsightGenerationResult:
    """
    Outcome of generate_verified_insight — deliberately never raises, since
    it's shared by an HTTP endpoint (which turns specific `reason`s into the
    right 400) and a background job (which just logs and moves to the next
    record). `insight` is set only on a real, persisted, verified Insight;
    every other case leaves it None with `reason` explaining why (and
    `draft` populated too when an LLM draft existed but failed verification,
    same as the two endpoints already returned before this was extracted).

    `verification` is the full VerificationResult (category/ai_said/
    we_verified included) when a draft existed but failed verification —
    None for every other failure reason (no_reasoning_prompt,
    unconfirmed_relationship, no_llm_provider, no_source_record), where
    there was never a draft to verify in the first place. Lets a caller
    (see app/workers/worker.py's run log) render the full plain-language
    Status → What AI said → What we verified → Why it failed hierarchy
    instead of just the raw `reason` string.
    """
    insight: Insight | None
    reason: str | None = None
    draft: dict | None = None
    verification: VerificationResult | None = None


@dataclass
class AssembledCheck:
    """
    Everything generate_insight_draft needs to build a prompt for one
    (context_object, relationship-or-self, record) check, resolved but not
    yet sent to an LLM. Split out of generate_verified_insight so a second
    caller — estimate_check_tokens, used to preview token cost *before*
    a check runs (see app/workers/worker.py's estimate_reasoning_sweep) —
    can reuse the exact real assembly logic instead of approximating it.
    """
    reasoning_prompt: str
    source_record: dict
    related_object_name: str | None
    related_records: list[dict]
    source_descriptions: dict[str, str]
    related_descriptions: dict[str, str]
    additional_context: dict[str, list[dict]]


async def assemble_check(
    session: AsyncSession,
    tenant_id: int,
    source: ContextObject,
    relationship: Relationship | None,
    instance_id: int | None,
    record_id: str | None,
) -> tuple[AssembledCheck | None, str | None]:
    """
    Resolves the source record, traverses the relationship (or resolves
    the self-check case when relationship is None), and assembles sibling
    relationship context — everything short of actually calling the LLM.
    Returns (assembled, None) on success, or (None, reason) for one of the
    same structural skip reasons generate_verified_insight has always
    returned (no_reasoning_prompt/no_source_record/unconfirmed_relationship).
    """
    reasoning_prompt = relationship.reasoning_prompt if relationship is not None else source.self_reasoning_prompt
    if not reasoning_prompt:
        return None, "no_reasoning_prompt"

    source_record = await get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    )
    if not source_record:
        return None, "no_source_record"

    related_object_name = None
    related_records: list[dict] = []
    related_descriptions: dict[str, str] = {}
    if relationship is not None:
        related_object_name = relationship.related_object_name
        try:
            related_records = await traverse_relationship(session, relationship, source_record)
        except UnconfirmedRelationshipError:
            return None, "unconfirmed_relationship"
        target_result = await session.execute(
            select(ContextObject).where(
                ContextObject.tenant_id == tenant_id,
                ContextObject.name == relationship.related_object_name,
            )
        )
        target = target_result.scalar()
        related_descriptions = (
            await get_context_object_attribute_descriptions(session, target.id, tenant_id) if target else {}
        )

    additional_context = await assemble_context(session, source, source_record)
    source_descriptions = await get_context_object_attribute_descriptions(session, source.id, tenant_id)

    return (
        AssembledCheck(
            reasoning_prompt=reasoning_prompt,
            source_record=source_record,
            related_object_name=related_object_name,
            related_records=related_records,
            source_descriptions=source_descriptions,
            related_descriptions=related_descriptions,
            additional_context=additional_context,
        ),
        None,
    )


async def estimate_check_tokens(
    session: AsyncSession,
    tenant_id: int,
    source: ContextObject,
    relationship: Relationship | None,
    instance_id: int | None,
    record_id: str | None,
) -> int | None:
    """
    Rough input-token estimate for one check, without calling an LLM —
    the real assembled prompt's length divided by ~4 chars/token (the
    standard rough heuristic for English text; not a real tokenizer
    count, good enough for a ballpark preview, not billing-grade
    precision). Returns None if this check wouldn't actually run at all
    (see assemble_check) — nothing to estimate for a check that has no
    prompt configured or an unconfirmed relationship.
    """
    assembled, reason = await assemble_check(session, tenant_id, source, relationship, instance_id, record_id)
    if assembled is None:
        return None
    prompt = build_user_prompt(
        assembled.related_object_name,
        assembled.reasoning_prompt,
        assembled.source_record,
        assembled.related_records,
        assembled.source_descriptions,
        assembled.related_descriptions,
        assembled.additional_context,
        source.name,
    )
    return len(prompt) // 4


async def _supersede_stale_open_insight(
    session: AsyncSession,
    tenant_id: int,
    context_object_id: int,
    relationship_id: int | None,
    source_record_id: str,
) -> None:
    """
    Marks any existing OPEN Insight for this exact (context_object,
    relationship-or-self, record) triple as "superseded" — the enforcement
    point for "never more than one open Insight per triple," now that a
    genuine data change (the only way execution reaches here with an open
    Insight still present — see app/workers/worker.py's
    _already_checked_and_unchanged, the sole gate deciding whether a check
    runs at all) is allowed to produce a fresh one instead of being
    unconditionally blocked (the stale-Insight gap found live 2026-08-20:
    changing an invoice's quantity while its Insight was still open left
    it silently showing the old value until a human happened to resolve it).

    "superseded" is deliberately its own status, not a reuse of
    "resolved"/"disputed" — nobody reviewed this one; the system
    invalidated it because the underlying data moved, not because a human
    acted on it. Runs for every generate_verified_insight caller (the
    scheduled sweep, the immediate per-instance trigger, and the manual
    Admin "Generate Insight" endpoints) so the invariant holds regardless
    of which path produced the new Insight.
    """
    stale = (
        await session.execute(
            select(Insight).where(
                Insight.tenant_id == tenant_id,
                Insight.context_object_id == context_object_id,
                Insight.relationship_id == relationship_id,
                Insight.source_record_id == source_record_id,
                Insight.status == "open",
            )
        )
    ).scalar()
    if stale is not None:
        stale.status = "superseded"
        await session.commit()


async def generate_verified_insight(
    session: AsyncSession,
    tenant_id: int,
    source: ContextObject,
    relationship: Relationship | None,
    instance_id: int | None,
    record_id: str | None,
) -> InsightGenerationResult:
    """
    The real, shared Insight pipeline (TASKS.md Section 4): assemble_check,
    then call the LLM for a structured draft, independently re-verify
    every citation/computation, and persist + route stakeholders only if
    verification holds.

    Extracted from what were previously two near-identical endpoint bodies
    (generate_insight_endpoint / generate_self_insight_endpoint in
    app/api/context_objects.py) so a third caller — the nightly scheduled
    reasoning job in app/workers/worker.py — can drive the exact same
    pipeline instead of re-deriving it. Both endpoints still own their own
    HTTP-specific 400s (missing prompt, unconfirmed relationship) by
    checking `reason` after calling this; the job just logs and continues.
    """
    assembled, reason = await assemble_check(session, tenant_id, source, relationship, instance_id, record_id)
    if assembled is None:
        return InsightGenerationResult(None, reason=reason)

    draft = await generate_insight_draft(
        session,
        tenant_id,
        source.source_id if source.source_type == "application" else None,
        instance_id,
        assembled.related_object_name,
        assembled.reasoning_prompt,
        assembled.source_record,
        assembled.related_records,
        assembled.source_descriptions,
        assembled.related_descriptions,
        assembled.additional_context,
        source.name,
    )
    if draft is None:
        return InsightGenerationResult(None, reason="no_llm_provider")

    verification = verify_insight(draft, assembled.source_record, source.name, assembled.additional_context)
    draft_payload = {
        "claim": draft.claim,
        "severity": draft.severity,
        "citations": [{"source": c.source, "field": c.field, "value": c.value} for c in draft.citations],
        "computation": (
            {
                "operation": draft.computation.operation,
                "operands": draft.computation.operands,
                "result": draft.computation.result,
            }
            if draft.computation
            else None
        ),
    }
    if not verification.verified:
        return InsightGenerationResult(None, reason=verification.reason, draft=draft_payload, verification=verification)

    relationship_id = relationship.id if relationship is not None else None
    source_record_id = str(instance_id if instance_id is not None else record_id)
    await _supersede_stale_open_insight(session, tenant_id, source.id, relationship_id, source_record_id)

    insight = Insight(
        tenant_id=tenant_id,
        context_object_id=source.id,
        relationship_id=relationship_id,
        source_record_id=source_record_id,
        claim=draft.claim,
        severity=draft.severity,
        citations=draft_payload["citations"],
        computation=draft_payload["computation"],
    )
    session.add(insight)
    await session.commit()
    await session.refresh(insight)

    await route_stakeholders(session, tenant_id, insight, source.id, assembled.source_record, assembled.additional_context)

    return InsightGenerationResult(insight)
