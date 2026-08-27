"""
Context Object relationship traversal — the mechanism that turns a
confirmed Relationship into cross-object data for reasoning.

Non-negotiable (see CLAUDE.md): AI-suggested relationships are never
auto-applied, and — more broadly, since this codebase makes no distinction
once confirmed — NO relationship traverses, regardless of suggested_by or
confidence, until a human has explicitly confirmed it. This is the one rule
in the whole system that must never regress.
"""
from pathlib import Path

from sqlalchemy import select

from app.connectors.mock import MockConnector
from app.db import AsyncSession
from app.models import (
    Connector,
    ConnectorAttribute,
    ContextObject,
    ContextObjectAttribute,
    ExtractedField,
    ApplicationInstance,
    Relationship,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# What each simulated Connector.type (a system/credential — "our
# Salesforce org") makes available, and what backs each of its object
# types: a fixture file for MockConnector to load, plus a display label
# for the Admin UI's pickers. Two-level on purpose — one real integration
# (one login) typically exposes several object types (Salesforce Cases
# *and* Deals *and* Contacts, all through the same connection), so
# "which system" and "which object type" are separate choices: the
# Connector picks the system, a Context Object (or a ConnectorAttribute
# selection) picks the object type within it. This is platform config
# (which connector "kinds" this POC simulates), not tenant data, same
# reasoning as app/llm/pricing.py living in code rather than the DB. A
# real integration (OAuth, live API polling) would replace this per
# object type, not change how Connector or ContextObject reference it.
CONNECTOR_TYPE_REGISTRY: dict[str, dict] = {
    "servicenow": {
        "label": "ServiceNow",
        "object_types": {
            "incident": {"label": "Incidents", "fixture_path": "fixtures/servicenow_incidents.json"},
        },
    },
    "salesforce": {
        "label": "Salesforce",
        "object_types": {
            "case": {"label": "Cases", "fixture_path": "fixtures/salesforce_cases.json"},
            "deal": {"label": "Deals", "fixture_path": "fixtures/salesforce_deals.json"},
        },
    },
    "workday": {
        "label": "Workday",
        "object_types": {
            "employee": {"label": "Employees", "fixture_path": "fixtures/workday_employees.json"},
        },
    },
    "netsuite": {
        "label": "NetSuite",
        "object_types": {
            "purchaseorder": {"label": "Purchase Orders", "fixture_path": "fixtures/netsuite_purchase_orders.json"},
        },
    },
    "okta": {
        "label": "Okta",
        "object_types": {
            # Real seat *usage* (as opposed to licensed seat *count*, which
            # only ever comes from a contract/license document) has to come
            # from somewhere that actually observes logins — an SSO/identity
            # provider's app-assignment data, not anything a vendor contract
            # or PO would ever state. This is what makes the "unused
            # licenses" Insight genuinely real instead of a typed-in number.
            "app_usage": {"label": "App Usage", "fixture_path": "fixtures/okta_app_usage.json"},
        },
    },
}


class ConnectorConfig:
    """Resolved (fixture_path, object_type, selected_attributes) for a connector-backed Context Object."""

    def __init__(self, fixture_path: str, object_type: str, selected_attributes: set[str]):
        self.fixture_path = fixture_path
        self.object_type = object_type
        self.selected_attributes = selected_attributes

    def filter_record(self, record: dict) -> dict:
        """Keep only the attributes the admin selected for this Connector — the whole point of selection."""
        return {k: v for k, v in record.items() if k in self.selected_attributes}


async def _resolve_connector_config(
    session: AsyncSession, context_object: ContextObject
) -> ConnectorConfig | None:
    """
    For a connector-backed Context Object, look up its real Connector row
    (source_id -> Connector.id), resolve (connector.type,
    context_object.source_object_type) to a fixture via
    CONNECTOR_TYPE_REGISTRY's two-level structure, and load which
    attributes the admin selected *for that object type* (ConnectorAttribute
    — EP1's counterpart to FieldDefinition, now scoped per object type
    since two object types from the same Connector rarely share a field
    vocabulary). Returns None if the Connector doesn't exist (deleted,
    wrong tenant), its type isn't recognized, or source_object_type isn't
    set/valid for that system — all "nothing to fetch," not an error. An
    empty selected_attributes set is NOT None — it means the connector
    exists but nothing's been selected yet, so every record filters down to
    empty, same as an Application with no FieldDefinitions extracting nothing.
    """
    result = await session.execute(
        select(Connector).where(
            Connector.id == context_object.source_id,
            Connector.tenant_id == context_object.tenant_id,
        )
    )
    connector = result.scalar()
    if connector is None:
        return None
    system = CONNECTOR_TYPE_REGISTRY.get(connector.type)
    if system is None:
        return None
    object_type = context_object.source_object_type
    entry = system["object_types"].get(object_type) if object_type else None
    if entry is None:
        return None

    attrs_result = await session.execute(
        select(ConnectorAttribute.attribute_name).where(
            ConnectorAttribute.connector_id == connector.id,
            ConnectorAttribute.tenant_id == connector.tenant_id,
            ConnectorAttribute.object_type == object_type,
        )
    )
    selected = set(attrs_result.scalars().all())

    return ConnectorConfig(entry["fixture_path"], object_type, selected)


async def get_connector_source_record(
    session: AsyncSession, context_object: ContextObject, record_id: str
) -> dict | None:
    """
    Fetch one real connector record by its natural id (e.g. "INC0010142")
    for use as `source_record` in traversal/reasoning — the connector-
    backed counterpart to reading one ApplicationInstance's ExtractedFields.
    Filtered to the Connector's selected attributes, same as every other
    connector-record read. Returns None if the Connector/record doesn't
    exist (caller 404s).
    """
    config = await _resolve_connector_config(session, context_object)
    if config is None:
        return None
    mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / config.fixture_path, config.object_type)
    record = await mock_connector.fetch_record_by_id(config.object_type, record_id)
    if record is None:
        return None
    return config.filter_record(record)


class UnconfirmedRelationshipError(Exception):
    """Raised when traversal is attempted on a Relationship that hasn't been confirmed."""


def _parse_join_condition(join_condition: str) -> tuple[str, str]:
    """
    Parse "invoice.po_number = purchase_order.po_number" (or an unprefixed
    side, e.g. "vendor_id = affected_ci.vendor_id") into
    (source_field, target_field) — the field name to read off the record
    being reasoned about, and the field name to match against on the
    related object. The `object_name.` prefix, if present, is discarded
    rather than checked against the actual object names: it's documentation
    for whoever authored the join_condition, not something the join can
    rely on (join_conditions predating this parser use prefixes like
    "affected_ci" that don't match any real Context Object name).
    """
    left, _, right = join_condition.partition("=")
    source_field = left.strip().rsplit(".", 1)[-1]
    target_field = right.strip().rsplit(".", 1)[-1]
    return source_field, target_field


async def get_context_object_attribute_filter(
    session: AsyncSession, context_object: ContextObject
) -> set[str] | None:
    """
    Selected ContextObjectAttribute names for this object, or None if
    nothing's been selected — the None case means "no additional
    narrowing," not "expose nothing" (see ContextObjectAttribute
    docstring: opt-in, not opt-out).
    """
    result = await session.execute(
        select(ContextObjectAttribute.attribute_name).where(
            ContextObjectAttribute.context_object_id == context_object.id,
            ContextObjectAttribute.tenant_id == context_object.tenant_id,
        )
    )
    names = set(result.scalars().all())
    return names or None


async def get_context_object_attribute_descriptions(
    session: AsyncSession, context_object_id: int, tenant_id: int
) -> dict[str, str]:
    """attribute_name -> description for this Context Object's selected attributes that actually have one (non-null, non-empty)."""
    result = await session.execute(
        select(ContextObjectAttribute.attribute_name, ContextObjectAttribute.description).where(
            ContextObjectAttribute.context_object_id == context_object_id,
            ContextObjectAttribute.tenant_id == tenant_id,
        )
    )
    return {name: description for name, description in result.all() if description}


def _apply_attribute_filter(record: dict, attribute_filter: set[str] | None) -> dict:
    """Keep only selected attributes (plus always-kept `_`-prefixed metadata keys) when a filter is set."""
    if attribute_filter is None:
        return record
    return {k: v for k, v in record.items() if k in attribute_filter or k.startswith("_")}


async def _fetch_application_records(
    session: AsyncSession, target: ContextObject, target_field: str, match_value: str
) -> list[dict]:
    """Find real (non-test) instances of the target's Application whose target_field matches match_value."""
    result = await session.execute(
        select(ExtractedField.application_instance_id)
        .join(ApplicationInstance, ApplicationInstance.id == ExtractedField.application_instance_id)
        .where(
            ExtractedField.tenant_id == target.tenant_id,
            ExtractedField.field_name == target_field,
            ExtractedField.value == match_value,
            ApplicationInstance.application_id == target.source_id,
            ApplicationInstance.is_test.is_(False),
        )
    )
    instance_ids = result.scalars().all()

    attribute_filter = await get_context_object_attribute_filter(session, target)
    records = []
    for instance_id in instance_ids:
        fields_result = await session.execute(
            select(ExtractedField).where(ExtractedField.application_instance_id == instance_id)
        )
        record = {f.field_name: f.value for f in fields_result.scalars().all()}
        record["_instance_id"] = instance_id
        records.append(_apply_attribute_filter(record, attribute_filter))
    return records


async def _fetch_connector_records(
    session: AsyncSession, target: ContextObject, target_field: str, match_value: str
) -> list[dict]:
    """
    Find connector-backed records (via MockConnector fixture data) whose
    target_field matches match_value. Matching runs against the raw source
    record (a real API's WHERE clause isn't limited to only the fields
    you've chosen to read back) — only the *returned* record is filtered to
    the Connector's selected attributes.
    """
    config = await _resolve_connector_config(session, target)
    if config is None:
        return []
    mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / config.fixture_path, config.object_type)
    records = await mock_connector.fetch_records(config.object_type, filters={target_field: match_value})
    attribute_filter = await get_context_object_attribute_filter(session, target)
    return [_apply_attribute_filter(config.filter_record(r), attribute_filter) for r in records]


async def sample_context_object_fields(session: AsyncSession, context_object: ContextObject) -> dict[str, list[str]]:
    """
    Collect field_name -> observed values across every real record of this
    Context Object, for AI-suggested-relationship scoring (see
    app/services/relationship_suggestions.py). Same source_type branch as
    traversal, just unfiltered — every real record instead of ones matching
    one specific value.
    """
    attribute_filter = await get_context_object_attribute_filter(session, context_object)
    if context_object.source_type == "application":
        result = await session.execute(
            select(ExtractedField.field_name, ExtractedField.value)
            .join(ApplicationInstance, ApplicationInstance.id == ExtractedField.application_instance_id)
            .where(
                ExtractedField.tenant_id == context_object.tenant_id,
                ApplicationInstance.application_id == context_object.source_id,
                ApplicationInstance.is_test.is_(False),
            )
        )
        samples: dict[str, list[str]] = {}
        for field_name, value in result.all():
            if attribute_filter is not None and field_name not in attribute_filter:
                continue
            samples.setdefault(field_name, []).append(value)
        return samples
    elif context_object.source_type == "connector":
        config = await _resolve_connector_config(session, context_object)
        if config is None:
            return {}
        mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / config.fixture_path, config.object_type)
        records = await mock_connector.fetch_records(config.object_type)
        samples = {}
        for record in records:
            filtered = _apply_attribute_filter(config.filter_record(record), attribute_filter)
            for field_name, value in filtered.items():
                samples.setdefault(field_name, []).append(str(value))
        return samples
    return {}


async def sample_context_object_records(session: AsyncSession, context_object: ContextObject) -> list[dict]:
    """
    Collect this Context Object's real records intact (one dict per real
    instance or connector record) — for the Admin UI's "what does this
    object actually contain" view. Distinct from sample_context_object_fields,
    which flattens the same data into field_name -> [values] for AI-
    suggestion scoring; this keeps each record together for human display.
    """
    attribute_filter = await get_context_object_attribute_filter(session, context_object)
    if context_object.source_type == "application":
        result = await session.execute(
            select(ApplicationInstance.id, ApplicationInstance.state).where(
                ApplicationInstance.application_id == context_object.source_id,
                ApplicationInstance.tenant_id == context_object.tenant_id,
                ApplicationInstance.is_test.is_(False),
            )
        )
        records = []
        for instance_id, state in result.all():
            fields_result = await session.execute(
                select(ExtractedField).where(ExtractedField.application_instance_id == instance_id)
            )
            fields = {f.field_name: f.value for f in fields_result.scalars().all()}
            record = {"_instance_id": instance_id, "_state": state, **fields}
            records.append(_apply_attribute_filter(record, attribute_filter))
        return records
    elif context_object.source_type == "connector":
        config = await _resolve_connector_config(session, context_object)
        if config is None:
            return []
        mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / config.fixture_path, config.object_type)
        records = await mock_connector.fetch_records(config.object_type)
        # `_record_id` mirrors application-backed records' `_instance_id` —
        # guaranteed identity metadata that survives both filter passes
        # regardless of whether "id" itself was ever selected as a
        # ConnectorAttribute (an admin narrowing to reasoning-relevant
        # fields has no reason to select a system's raw internal id). Without
        # this, a Context Object whose admin never selected "id" has no
        # reliable per-record identity at all once filtered — the record
        # picker/test-with-this-record flows need one regardless.
        result = []
        for r in records:
            record_id = str(r.get("id", ""))
            filtered = _apply_attribute_filter(config.filter_record(r), attribute_filter)
            result.append({"_record_id": record_id, **filtered})
        return result
    return []


async def traverse_relationship(
    session: AsyncSession, relationship: Relationship, source_record: dict
) -> list[dict]:
    """
    Fetch the related records for a confirmed Relationship.

    Refuses unconditionally — by raising, not by silently returning an
    empty list, which would be indistinguishable from "confirmed, but
    genuinely no matches" — if relationship.confirmed_at is None. This
    check runs first, before any data access, regardless of how confident
    an AI suggestion was or whether matching data actually exists.

    `source_record` is a flat field_name -> value dict for the specific
    record being reasoned about (e.g. one Invoice instance's extracted
    fields) — deliberately a plain dict rather than an ApplicationInstance,
    since the owning Context Object may itself be connector-sourced (EP1)
    with no ApplicationInstance at all (see CLAUDE.md: EP1 and EP2 produce
    the same node type, same traversal rules).

    join_condition is parsed to get (source_field, target_field); the
    related Context Object is looked up by name (Relationship.related_
    object_name is a plain string, not FK'd — see model docstring), then
    branches on *its* source_type to decide where to actually fetch data:
    a direct ExtractedField query for "application", MockConnector fixture
    data for "connector". If source_field is missing from source_record, or
    the related Context Object doesn't exist yet (not configured), this
    returns an empty list rather than raising — those are "nothing to
    traverse to yet" states, not violations of the confirm-before-traverse
    rule.
    """
    if relationship.confirmed_at is None:
        raise UnconfirmedRelationshipError(
            f"Relationship {relationship.id} is not confirmed — refusing to traverse"
        )

    source_field, target_field = _parse_join_condition(relationship.join_condition)
    if source_field not in source_record:
        return []
    match_value = source_record[source_field]

    result = await session.execute(
        select(ContextObject).where(
            ContextObject.tenant_id == relationship.tenant_id,
            ContextObject.name == relationship.related_object_name,
        )
    )
    target = result.scalar()
    if target is None:
        return []

    if target.source_type == "application":
        return await _fetch_application_records(session, target, target_field, match_value)
    elif target.source_type == "connector":
        return await _fetch_connector_records(session, target, target_field, match_value)
    return []


async def assemble_context(
    session: AsyncSession, source: ContextObject, source_record: dict
) -> dict[str, list[dict]]:
    """
    Pull every one of this Context Object's *confirmed* relationships into
    one combined structure, keyed by related_object_name — e.g.
    `{"Vendor_Contract": [...], "Incident": [...]}`. This is what makes a
    single reasoning call see data from multiple relationships at once
    instead of just the one relationship being tested (see TASKS.md
    Section 4 — this is the "context assembly" step).

    One hop only, not transitive: an instance's own confirmed relationships,
    not its related objects' relationships in turn. For this vertical
    that's sufficient — Invoice already holds direct confirmed relationships
    to Vendor_Contract, Purchase_Order, and Incident, so one hop already
    puts a contract's SLA terms and an incident's timestamps in the same
    assembled context without needing to traverse through the contract.

    Unconfirmed relationships are silently skipped, not raised on —
    assembly should degrade gracefully (less context available) rather
    than fail entirely because one relationship isn't confirmed yet; the
    non-negotiable rule still holds because `traverse_relationship` is
    never even called for an unconfirmed one here.
    """
    result = await session.execute(
        select(Relationship).where(
            Relationship.context_object_id == source.id,
            Relationship.tenant_id == source.tenant_id,
            Relationship.confirmed_at.isnot(None),
        )
    )
    relationships = result.scalars().all()

    assembled: dict[str, list[dict]] = {}
    for rel in relationships:
        records = await traverse_relationship(session, rel, source_record)
        assembled[rel.related_object_name] = records
    return assembled


async def get_context_object_by_id(
    session: AsyncSession, context_object_id: int, tenant_id: int
) -> ContextObject | None:
    """
    Plain lookup, returns None rather than raising — a service-layer twin of
    app/api/context_objects.py's private _get_context_object_or_404, needed
    so app/api/applications.py (validating InstanceCreationTrigger.target_context_object_id)
    can reuse it without an api-to-api import (app/api/context_objects.py
    already imports from app/api/insights.py; applications.py doing the
    same from context_objects.py risks the same circularity get_source_record_for_context_object
    was written to avoid).
    """
    result = await session.execute(
        select(ContextObject).where(
            ContextObject.id == context_object_id,
            ContextObject.tenant_id == tenant_id,
        )
    )
    return result.scalar()


async def get_source_record_for_context_object(
    session: AsyncSession,
    source: ContextObject,
    tenant_id: int,
    instance_id: int | None,
    record_id: str | None,
) -> dict | None:
    """
    Resolve `source_record` for either source_type — instance_id (an
    ApplicationInstance id) for "application", record_id (a connector's
    own natural id) for "connector". Returns None rather than raising
    (unlike the API layer's near-identical helper in
    app/api/context_objects.py) so callers outside that router — e.g. the
    Insight detail endpoint in app/api/insights.py — can reuse this without
    an api-to-api import (app/api/context_objects.py already imports from
    app/api/insights.py, so the reverse would be circular).
    """
    if source.source_type == "application" and instance_id is not None:
        result = await session.execute(
            select(ExtractedField).where(
                ExtractedField.application_instance_id == instance_id,
                ExtractedField.tenant_id == tenant_id,
            )
        )
        fields = {f.field_name: f.value for f in result.scalars().all()}
        return fields or None
    if source.source_type == "connector" and record_id is not None:
        return await get_connector_source_record(session, source, record_id)
    return None


async def get_related_context_objects(
    session: AsyncSession, tenant_id: int, source: ContextObject
) -> dict[str, ContextObject]:
    """
    `source` itself, plus every one of its confirmed relationships' target
    Context Object, keyed by name — the set of Context Object types an
    Insight generated from `source` could plausibly cite (since
    generate_insight_endpoint gives the LLM `source`'s own data plus every
    confirmed relationship's data via assemble_context). Shared by
    stakeholder routing (which role owns a cited object type) and the
    Insight detail view (which object a citation's free-text source label
    actually refers to, e.g. for field descriptions).
    """
    candidates: dict[str, ContextObject] = {source.name: source}

    rel_result = await session.execute(
        select(Relationship).where(
            Relationship.context_object_id == source.id,
            Relationship.tenant_id == tenant_id,
            Relationship.confirmed_at.isnot(None),
        )
    )
    for rel in rel_result.scalars().all():
        target_result = await session.execute(
            select(ContextObject).where(
                ContextObject.tenant_id == tenant_id, ContextObject.name == rel.related_object_name
            )
        )
        target = target_result.scalar()
        if target is not None:
            candidates[target.name] = target

    return candidates


def match_citation_source(label: str, candidates: dict[str, ContextObject]) -> ContextObject | None:
    """
    Fuzzy-match a citation's free-text `source` label (LLM-authored, not an
    FK) against real Context Object names — case/spacing-tolerant
    substring match, same convention as insight_verification.py's
    _lookup_cited_value (which independently re-verifies the *value*; this
    only identifies *which object* a citation is about, for routing/
    description-lookup purposes).
    """
    normalized = label.strip().lower().replace(" ", "_")
    for name, context_object in candidates.items():
        normalized_name = name.lower()
        if normalized in normalized_name or normalized_name in normalized:
            return context_object
    return None
