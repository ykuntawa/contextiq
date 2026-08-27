"""
Stakeholder routing — given a high-severity Insight, resolve who needs to
know about it and persist a Notification for each. Only high-severity
Insights are routed: that's the same threshold that blocks instance
advancement (see app/services/instance_transitions.py's
has_blocking_insight), since a notification's whole purpose here is
"someone needs to act on this to unblock it" — a medium/low Insight that
doesn't block doesn't need the same review-task treatment.

Two distinct, independent routing paths (see Notification model docstring
for how a row from each is shaped differently), BOTH checked against
every Context Object an Insight's citations actually name — not just the
Insight's own source object. E.g. an SLA-breach Insight generated from
Invoice, citing Vendor_Contract, should be able to notify the contract's
own escalation_contact, not only Invoice's identity fields (Invoice
usually has none anyway) — a citation is a citation regardless of which
side of the relationship it's on.

1. Named-in-the-data person, via IdentityField — e.g. a contract's
   escalation_contact. Fits when the record itself names a specific
   individual.
2. Role-owner, via ContextObject.review_role_label — e.g. Invoice ->
   "AP Manager", Purchase_Order -> "Procurement Manager". Fits when the
   reviewer is whoever holds a role, not anyone named in the record.
   Which reference-object types are actually relevant is derived from the
   Insight's own (already-verified) citations, not assumed — an Insight
   that never cites the Purchase_Order shouldn't route to Procurement.

The actual send (Slack/email) is deliberately not implemented — see
Notification model docstring and CLAUDE.md's "flag a new external service
before adding one." This only ever produces routing records, not real
outbound messages.
"""
from sqlalchemy import select

from app.db import AsyncSession
from app.models import ContextObject, IdentityField, Insight, Notification, User
from app.services.context_objects import get_related_context_objects, match_citation_source
from app.services.identity import resolve_identity

_ROUTED_SEVERITY = "high"


async def resolve_cited_context_objects(
    session: AsyncSession, tenant_id: int, source: ContextObject, citations: list[dict]
) -> list[ContextObject]:
    """
    Which Context Objects (the source itself, or one of its confirmed
    relationships' targets) does this Insight's citations actually name?
    By the time an Insight is persisted every citation has already been
    verified to correspond to real data, so matching here (see
    get_related_context_objects/match_citation_source) is against a
    trustworthy set of names, not raw LLM output.
    """
    candidates = await get_related_context_objects(session, tenant_id, source)

    cited_sources = {c.get("source", "") for c in citations}
    matched: list[ContextObject] = []
    for cited in cited_sources:
        context_object = match_citation_source(cited, candidates)
        if context_object is not None:
            matched.append(context_object)

    return matched


async def get_authorized_roles(session: AsyncSession, tenant_id: int, insight: Insight) -> set[str]:
    """
    Which User.role values are allowed to resolve/dispute this Insight —
    the union of review_role_label across every Context Object its
    citations actually name (see resolve_cited_context_objects). Reuses
    the exact same "which object does this citation refer to" resolution
    routing uses, so "who's authorized to act" and "who gets notified"
    come from one concept, not two.

    An empty set means nothing's configured to gate against — callers
    should treat that as "open to anyone," not "no one," same permissive-
    when-unconfigured convention as ContextObjectAttribute's empty
    selection meaning "no additional narrowing."
    """
    source = await session.get(ContextObject, insight.context_object_id)
    if source is None:
        return set()
    cited = await resolve_cited_context_objects(session, tenant_id, source, insight.citations)
    return {c.review_role_label for c in cited if c.review_role_label}


async def route_stakeholders(
    session: AsyncSession,
    tenant_id: int,
    insight: Insight,
    source_context_object_id: int,
    source_record: dict,
    additional_context: dict[str, list[dict]] | None = None,
) -> list[Notification]:
    """
    Run both routing paths (named-person via IdentityField, role-owner via
    review_role_label) against every Context Object the Insight's
    citations actually name — source and cited-related alike — and
    persist one Notification per match. Returns an empty list for
    anything below the routed severity, or when nothing was found to
    route — both legitimate "nothing to route" outcomes, not errors.

    `additional_context` (from app/services/context_objects.py's
    assemble_context, same structure generate_insight_endpoint already
    computes) supplies the real record for any cited object *other* than
    the source — needed to resolve a cited object's own IdentityField
    values (e.g. Vendor_Contract's escalation_contact). Optional: omitted
    (e.g. from a caller with no cheap way to get it) just means routing
    degrades to source-object-only for the IdentityField path, same as
    before this was generalized — the role-owner path is unaffected
    either way, since it only needs review_role_label, not record data.
    """
    if insight.severity != _ROUTED_SEVERITY:
        return []

    source = await session.get(ContextObject, source_context_object_id)
    if source is None:
        return []

    cited_context_objects = await resolve_cited_context_objects(
        session, tenant_id, source, insight.citations
    )

    records_by_object_id: dict[int, dict] = {source.id: source_record}
    if additional_context:
        for context_object in cited_context_objects:
            if context_object.id in records_by_object_id:
                continue
            records = additional_context.get(context_object.name)
            if records:
                records_by_object_id[context_object.id] = records[0]

    notifications: list[Notification] = []

    for context_object in cited_context_objects:
        record = records_by_object_id.get(context_object.id)
        if record is None:
            continue

        identity_result = await session.execute(
            select(IdentityField).where(
                IdentityField.context_object_id == context_object.id,
                IdentityField.tenant_id == tenant_id,
            )
        )
        for field in identity_result.scalars().all():
            raw_value = record.get(field.field_name)
            if not raw_value:
                continue

            resolved = await resolve_identity(raw_value)
            notifications.append(
                Notification(
                    tenant_id=tenant_id,
                    insight_id=insight.id,
                    identity_field_id=field.id,
                    role_label=field.role_label,
                    raw_value=raw_value,
                    recipient_name=resolved.get("name") if resolved else None,
                    recipient_email=resolved.get("email") if resolved else raw_value,
                    matched_directory=resolved is not None,
                )
            )

    seen_roles: set[str] = set()
    for context_object in cited_context_objects:
        role_label = context_object.review_role_label
        if not role_label or role_label in seen_roles:
            continue
        seen_roles.add(role_label)

        users_result = await session.execute(
            select(User).where(User.tenant_id == tenant_id, User.role == role_label)
        )
        for user in users_result.scalars().all():
            notifications.append(
                Notification(
                    tenant_id=tenant_id,
                    insight_id=insight.id,
                    identity_field_id=None,
                    role_label=role_label,
                    raw_value=role_label,
                    recipient_name=None,
                    recipient_email=user.email,
                    matched_directory=True,
                )
            )

    for notification in notifications:
        session.add(notification)
    if notifications:
        await session.commit()
        for n in notifications:
            await session.refresh(n)

    return notifications
