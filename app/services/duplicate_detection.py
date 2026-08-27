"""
Duplicate-payment detection — a structurally different check from every
other Insight rule in this platform. Every existing rule compares one
record against *its own designated reference objects* (a specific
Contract, a specific PO). This compares a new record against the
*population* of other instances of the same Application, looking for one
that looks like the same real-world transaction submitted twice.

Two tiers:
- Exact match (this file's core, deterministic, no LLM): every
  admin-flagged FieldDefinition.is_duplicate_match_field matches exactly
  between two instances. Fully independently verifiable by construction —
  there's no interpretation involved, so there's nothing to "verify"
  separately the way insight_verification.py re-checks an LLM's claims.
- Near-duplicate (LLM-assisted, see check_for_near_duplicate): candidates
  that share the owning Context Object's identity_key but don't exact-match
  are handed to the LLM, and its claim is independently re-verified via the
  existing verify_insight() pass before anything is trusted — same
  hybrid design as every other Insight in this platform.
"""
import logging

from sqlalchemy import select

from app.db import AsyncSession
from app.models import ApplicationInstance, ContextObject, ExtractedField, FieldDefinition, Insight
from app.services.insight_verification import verify_insight
from app.services.reasoning import generate_insight_draft
from app.services.stakeholder_routing import route_stakeholders

logger = logging.getLogger("contextiq.duplicate_detection")


async def _context_object_for_application(
    session: AsyncSession, tenant_id: int, application_id: int
) -> ContextObject | None:
    return (
        await session.execute(
            select(ContextObject).where(
                ContextObject.tenant_id == tenant_id,
                ContextObject.source_type == "application",
                ContextObject.source_id == application_id,
            )
        )
    ).scalar()


async def _instance_fields(session: AsyncSession, tenant_id: int, instance_id: int) -> dict[str, str]:
    return {
        f.field_name: f.value
        for f in (
            await session.execute(
                select(ExtractedField).where(
                    ExtractedField.application_instance_id == instance_id,
                    ExtractedField.tenant_id == tenant_id,
                )
            )
        ).scalars().all()
    }


def _records_match(new_fields: dict, candidate_fields: dict, match_field_names: list[str]) -> bool:
    """
    True iff every named field is present and string-equal (after
    stripping whitespace) on both sides. Never matches on an empty
    match_field_names list — no config means no opinion, not "everything
    matches."
    """
    if not match_field_names:
        return False
    for name in match_field_names:
        if name not in new_fields or name not in candidate_fields:
            return False
        if str(new_fields[name]).strip() != str(candidate_fields[name]).strip():
            return False
    return True


async def find_exact_duplicate(
    session: AsyncSession, tenant_id: int, source: ContextObject, application_id: int, instance_id: int
) -> tuple[ApplicationInstance, list[str], dict, dict] | None:
    """
    Returns (duplicate_of, matched_field_names, new_fields, candidate_fields)
    for the first other non-test instance of this Application whose
    duplicate-match fields all equal this instance's — or None if this
    Application has no match fields configured, this instance is already
    flagged, or nothing matches.
    """
    already_flagged = (
        await session.execute(
            select(Insight).where(
                Insight.tenant_id == tenant_id,
                Insight.context_object_id == source.id,
                Insight.source_record_id == str(instance_id),
                Insight.insight_type == "duplicate",
                Insight.status == "open",
            )
        )
    ).scalar()
    if already_flagged is not None:
        return None

    match_fields = (
        await session.execute(
            select(FieldDefinition.field_name).where(
                FieldDefinition.application_id == application_id,
                FieldDefinition.tenant_id == tenant_id,
                FieldDefinition.is_duplicate_match_field.is_(True),
            )
        )
    ).scalars().all()
    if not match_fields:
        return None

    new_fields = await _instance_fields(session, tenant_id, instance_id)

    candidates = (
        await session.execute(
            select(ApplicationInstance).where(
                ApplicationInstance.application_id == application_id,
                ApplicationInstance.tenant_id == tenant_id,
                ApplicationInstance.id != instance_id,
                ApplicationInstance.is_test.is_(False),
            )
        )
    ).scalars().all()

    # One query per candidate — fine at this platform's current (POC) data
    # scale; a single grouped query would be the optimization if this ever
    # needs to scale to thousands of instances per Application.
    for candidate in candidates:
        candidate_fields = await _instance_fields(session, tenant_id, candidate.id)
        if _records_match(new_fields, candidate_fields, match_fields):
            return candidate, list(match_fields), new_fields, candidate_fields

    return None


async def create_exact_duplicate_insight(
    session: AsyncSession,
    tenant_id: int,
    source: ContextObject,
    instance_id: int,
    duplicate_of: ApplicationInstance,
    matched_fields: list[str],
    new_fields: dict,
    candidate_fields: dict,
) -> Insight:
    citations = []
    for field_name in matched_fields:
        citations.append(
            {"source": f"{source.name} #{instance_id}", "field": field_name, "value": str(new_fields[field_name])}
        )
        citations.append(
            {
                "source": f"{source.name} #{duplicate_of.id}",
                "field": field_name,
                "value": str(candidate_fields[field_name]),
            }
        )

    claim = (
        f"{source.name} #{instance_id} appears to duplicate {source.name} #{duplicate_of.id} — "
        f"{', '.join(matched_fields)} all match exactly. Possible duplicate payment."
    )

    insight = Insight(
        tenant_id=tenant_id,
        context_object_id=source.id,
        relationship_id=None,
        source_record_id=str(instance_id),
        insight_type="duplicate",
        claim=claim,
        severity="high",
        citations=citations,
        computation=None,
    )
    session.add(insight)
    await session.commit()
    await session.refresh(insight)

    await route_stakeholders(session, tenant_id, insight, source.id, new_fields)

    return insight


async def check_for_exact_duplicate(
    session: AsyncSession, tenant_id: int, application_id: int, instance_id: int
) -> Insight | None:
    """
    Entry point called from the worker right after extraction (see
    app/workers/worker.py's extract_instance_fields_job). Returns the
    created Insight, or None if this Application has no Context Object,
    no match fields configured, or nothing matched.
    """
    source = await _context_object_for_application(session, tenant_id, application_id)
    if source is None:
        return None

    match = await find_exact_duplicate(session, tenant_id, source, application_id, instance_id)
    if match is None:
        return None

    duplicate_of, matched_fields, new_fields, candidate_fields = match
    insight = await create_exact_duplicate_insight(
        session, tenant_id, source, instance_id, duplicate_of, matched_fields, new_fields, candidate_fields
    )
    logger.info(
        "check_for_exact_duplicate: instance=%s duplicates instance=%s (fields=%s) -> insight=%s",
        instance_id, duplicate_of.id, matched_fields, insight.id,
    )
    return insight


_NEAR_DUPLICATE_CANDIDATE_LIMIT = 5


async def find_near_duplicate_candidates(
    session: AsyncSession,
    tenant_id: int,
    source: ContextObject,
    application_id: int,
    instance_id: int,
    limit: int = _NEAR_DUPLICATE_CANDIDATE_LIMIT,
) -> list[ApplicationInstance]:
    """
    Candidates for LLM-assisted near-duplicate review — other non-test
    instances of the same Application whose value for the owning Context
    Object's identity_key field (e.g. Invoice's vendor_id) matches this
    instance's exactly. This is a pre-filter, not the final answer: it
    bounds the LLM-call count to a small, plausible set (same vendor)
    instead of comparing against every instance ever created. Returns []
    if this instance has no value for the identity_key field at all.
    """
    new_fields = await _instance_fields(session, tenant_id, instance_id)
    identity_value = new_fields.get(source.identity_key)
    if identity_value is None:
        return []

    candidate_instances = (
        await session.execute(
            select(ApplicationInstance)
            .where(
                ApplicationInstance.application_id == application_id,
                ApplicationInstance.tenant_id == tenant_id,
                ApplicationInstance.id != instance_id,
                ApplicationInstance.is_test.is_(False),
            )
            .order_by(ApplicationInstance.created_at.desc())
        )
    ).scalars().all()

    matches = []
    for candidate in candidate_instances:
        candidate_fields = await _instance_fields(session, tenant_id, candidate.id)
        if candidate_fields.get(source.identity_key) == identity_value:
            matches.append(candidate)
        if len(matches) >= limit:
            break
    return matches


def _build_near_duplicate_prompt(source_label: str, candidate_label: str) -> str:
    return (
        f"Compare {source_label} against {candidate_label}, both records of the same type. "
        "If they look like the same real-world transaction submitted twice — even with small "
        "differences like a slightly different invoice number or an amount off by a small amount "
        "— say so clearly in your claim, and cite the specific fields that are suspiciously similar, "
        f'using exactly "{source_label}" and "{candidate_label}" as the citation source labels. '
        "If they are clearly different transactions, state that plainly instead — do not force a match."
    )


async def check_for_near_duplicate(
    session: AsyncSession, tenant_id: int, application_id: int, instance_id: int
) -> Insight | None:
    """
    Entry point called from the worker, only when check_for_exact_duplicate
    found nothing — no point running the more expensive, LLM-judged path
    when the cheap deterministic one already caught it. Tries each
    candidate in turn (closest/most-recent first), stopping at the first
    one the LLM flags *and* independent verification confirms — same
    hybrid LLM+Python trust model as every other Insight in this platform,
    via the existing verify_insight() pass, unmodified.
    """
    source = await _context_object_for_application(session, tenant_id, application_id)
    if source is None:
        return None

    candidates = await find_near_duplicate_candidates(session, tenant_id, source, application_id, instance_id)
    if not candidates:
        return None

    new_fields = await _instance_fields(session, tenant_id, instance_id)
    # No space in the label: insight_verification.py's _lookup_cited_value
    # normalizes a *citation's* source string (spaces -> underscores) but
    # not source_name/additional_context keys themselves, so a label
    # containing a literal space (e.g. "Invoice #55") never matches back —
    # confirmed live (every candidate rejected with "does not exist in the
    # real data" even though the field was real). Underscore-only avoids
    # the asymmetry entirely without touching that shared, widely-used
    # verification function.
    source_label = f"{source.name}_{instance_id}"

    for candidate in candidates:
        candidate_fields = await _instance_fields(session, tenant_id, candidate.id)
        candidate_label = f"{source.name}_{candidate.id}"
        additional_context = {candidate_label: [candidate_fields]}

        draft = await generate_insight_draft(
            session,
            tenant_id,
            application_id,
            instance_id,
            None,
            _build_near_duplicate_prompt(source_label, candidate_label),
            new_fields,
            [],
            additional_context=additional_context,
            source_name=source_label,
        )
        if draft is None:
            return None  # no LLM configured for this tenant — nothing more to try

        verification = verify_insight(draft, new_fields, source_label, additional_context)
        if not verification.verified:
            logger.info(
                "check_for_near_duplicate: instance=%s vs candidate=%s rejected: %s",
                instance_id, candidate.id, verification.reason,
            )
            continue

        insight = Insight(
            tenant_id=tenant_id,
            context_object_id=source.id,
            relationship_id=None,
            source_record_id=str(instance_id),
            insight_type="duplicate",
            claim=draft.claim,
            severity=draft.severity,
            citations=[{"source": c.source, "field": c.field, "value": c.value} for c in draft.citations],
            computation=None,
        )
        session.add(insight)
        await session.commit()
        await session.refresh(insight)

        await route_stakeholders(session, tenant_id, insight, source.id, new_fields, additional_context)

        logger.info(
            "check_for_near_duplicate: instance=%s flagged as near-duplicate of instance=%s -> insight=%s",
            instance_id, candidate.id, insight.id,
        )
        return insight

    return None
