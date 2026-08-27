"""Context Object routes — the reasoning layer unifying EP1 (connectors) and EP2 (Applications) into one graph."""
from datetime import datetime

from sqlalchemy import delete, select, update

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, model_validator

from app.auth import get_tenant_id
from app.db import AsyncSession, get_session
from app.models import (
    Application,
    ApplicationInstance,
    Connector,
    ConnectorAttribute,
    ContextObject,
    ContextObjectAttribute,
    ExternalWriteAttempt,
    ExtractedField,
    FieldDefinition,
    IdentityField,
    Insight,
    InsightResolutionTrigger,
    Relationship,
)
from app.services.context_objects import (
    UnconfirmedRelationshipError,
    assemble_context,
    get_connector_source_record,
    get_context_object_attribute_descriptions,
    sample_context_object_fields,
    sample_context_object_records,
    traverse_relationship,
)
from app.api.insights import to_insight_response
from app.services.identity import resolve_identity
from app.services.reasoning import estimate_check_tokens, generate_verified_insight, test_reasoning_prompt
from app.services.relationship_suggestions import suggest_best_match

router = APIRouter(prefix="/context-objects", tags=["context-objects"])
relationships_router = APIRouter(prefix="/relationships", tags=["context-objects"])
identity_fields_router = APIRouter(prefix="/identity-fields", tags=["context-objects"])

_VALID_SOURCE_TYPES = {"application", "connector"}


async def _get_context_object_or_404(
    session: AsyncSession, context_object_id: int, tenant_id: int
) -> ContextObject:
    """Fetch a ContextObject scoped to the caller's tenant, or raise 404."""
    result = await session.execute(
        select(ContextObject).where(
            ContextObject.id == context_object_id, ContextObject.tenant_id == tenant_id
        )
    )
    context_object = result.scalar()
    if context_object is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context Object not found")
    return context_object


async def _get_relationship_or_404(
    session: AsyncSession, context_object_id: int, relationship_id: int, tenant_id: int
) -> Relationship:
    """Fetch a Relationship scoped to both its owning Context Object and the caller's tenant, or raise 404."""
    result = await session.execute(
        select(Relationship).where(
            Relationship.id == relationship_id,
            Relationship.context_object_id == context_object_id,
            Relationship.tenant_id == tenant_id,
        )
    )
    relationship = result.scalar()
    if relationship is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")
    return relationship


async def _get_source_record(
    session: AsyncSession, source: ContextObject, instance_id: int, tenant_id: int
) -> dict:
    """
    Fetch one real instance's extracted fields as a flat dict — the
    `source_record` traversal and prompt-testing both need. 404s if the
    instance has no extracted fields (doesn't exist, or belongs to a
    different Application/tenant).
    """
    fields_result = await session.execute(
        select(ExtractedField)
        .join(ApplicationInstance, ApplicationInstance.id == ExtractedField.application_instance_id)
        .where(
            ExtractedField.application_instance_id == instance_id,
            ApplicationInstance.application_id == source.source_id,
            ApplicationInstance.tenant_id == tenant_id,
        )
    )
    source_record = {f.field_name: f.value for f in fields_result.scalars().all()}
    if not source_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No extracted fields found for instance {instance_id} of this Context Object's Application",
        )
    return source_record


async def _get_valid_identity_keys(
    session: AsyncSession,
    source_type: str,
    source_id: int,
    tenant_id: int,
    source_object_type: str | None = None,
) -> set[str]:
    """
    The real, explicitly-defined field/attribute names available on a
    source — FieldDefinition.field_name for an Application,
    ConnectorAttribute.attribute_name (selected, not just available, and
    scoped to source_object_type — see ConnectorAttribute model
    docstring: one Connector can expose several object types with
    different field vocabularies) for a Connector. Raises 404 if the
    source itself doesn't exist in this tenant. Shared by create and
    update — identity_key must always be revalidated against whichever
    source it's currently paired with.
    """
    if source_type == "application":
        result = await session.execute(
            select(Application).where(Application.id == source_id, Application.tenant_id == tenant_id)
        )
        if result.scalar() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Application {source_id} not found")
        fields_result = await session.execute(
            select(FieldDefinition.field_name).where(
                FieldDefinition.application_id == source_id, FieldDefinition.tenant_id == tenant_id
            )
        )
        return set(fields_result.scalars().all())
    elif source_type == "connector":
        result = await session.execute(
            select(Connector).where(Connector.id == source_id, Connector.tenant_id == tenant_id)
        )
        if result.scalar() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Connector {source_id} not found")
        if source_object_type is None:
            return set()
        attrs_result = await session.execute(
            select(ConnectorAttribute.attribute_name).where(
                ConnectorAttribute.connector_id == source_id,
                ConnectorAttribute.tenant_id == tenant_id,
                ConnectorAttribute.object_type == source_object_type,
            )
        )
        return set(attrs_result.scalars().all())
    return set()


class ContextObjectCreate(BaseModel):
    """
    Create a draft Context Object wrapping an existing Application (EP2) or
    Connector (EP1).

    source_type/source_id are required at creation, not added in a later
    step — CLAUDE.md's Admin wizard puts "connect sources" as step 1,
    before relationships/identity fields, so which existing thing this
    object wraps is part of creation itself.

    source_object_type is required when source_type="connector" — which
    of that Connector's available object types this Context Object reads
    (see Connector model docstring: one Connector/credential, several
    possible object types, e.g. Salesforce Cases vs. Deals). Ignored for
    source_type="application", where there's only ever one schema.
    """
    name: str
    identity_key: str
    source_type: str
    source_id: int
    source_object_type: str | None = None

    @model_validator(mode="after")
    def _validate_source_type(self):
        if self.source_type not in _VALID_SOURCE_TYPES:
            raise ValueError(f"source_type must be one of {sorted(_VALID_SOURCE_TYPES)}")
        if self.source_type == "connector" and not self.source_object_type:
            raise ValueError("source_object_type is required when source_type is 'connector'")
        return self


class ContextObjectResponse(BaseModel):
    """Context Object response."""
    id: int
    tenant_id: int
    name: str
    identity_key: str
    source_type: str
    source_id: int
    source_object_type: str | None
    status: str
    review_role_label: str | None
    self_reasoning_prompt: str | None

    class Config:
        from_attributes = True


@router.post("", response_model=ContextObjectResponse, status_code=status.HTTP_201_CREATED)
async def create_context_object(
    request: ContextObjectCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Create a draft Context Object. Starts in status="draft" (same
    draft/live convention as Application.status) — publishing comes later,
    once there's something meaningful to publish (relationships, identity
    fields).

    source_id is validated against a real row in this tenant — Application
    when source_type="application", Connector when source_type="connector"
    — a Context Object with no real source behind it isn't useful and 404s
    here instead of silently persisting either way.

    identity_key is also validated against that source's real, explicitly-
    defined schema — FieldDefinition.field_name for an Application,
    ConnectorAttribute.attribute_name (selected, not just available) for a
    Connector — same "only what's explicitly defined, never an arbitrary
    string" principle FieldDefinition and ConnectorAttribute already
    enforce one level down. A Connector with no attributes selected yet has
    nothing valid to pick, so creation 400s rather than accepting a key
    that could never actually match anything.
    """
    valid_keys = await _get_valid_identity_keys(
        session, request.source_type, request.source_id, tenant_id, request.source_object_type
    )
    if request.identity_key not in valid_keys:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"identity_key {request.identity_key!r} is not a field/attribute of this source. "
            f"Available: {sorted(valid_keys)}",
        )

    context_object = ContextObject(
        tenant_id=tenant_id,
        name=request.name,
        identity_key=request.identity_key,
        source_type=request.source_type,
        source_id=request.source_id,
        source_object_type=request.source_object_type if request.source_type == "connector" else None,
    )
    session.add(context_object)
    await session.commit()
    await session.refresh(context_object)

    return context_object


@router.get("", response_model=list[ContextObjectResponse])
async def list_context_objects(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List Context Objects for the current tenant."""
    result = await session.execute(
        select(ContextObject).where(ContextObject.tenant_id == tenant_id)
    )
    return result.scalars().all()


@router.get("/{context_object_id}", response_model=ContextObjectResponse)
async def get_context_object(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Fetch a single Context Object — used by the Admin detail page."""
    return await _get_context_object_or_404(session, context_object_id, tenant_id)


@router.delete("/{context_object_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_context_object(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Delete a Context Object and its own configuration — outgoing
    Relationships, ContextObjectAttributes, IdentityFields. Refuses (409)
    if any Insight has ever cited this object as its source: an Insight is
    a real finding with its own audit trail (resolve/dispute history,
    routed Notifications), not disposable config, so deleting it isn't
    something this endpoint does silently — there's no DELETE /insights
    today, which is deliberate.

    Other Context Objects' Relationships pointing at this one by name
    (Relationship.related_object_name is a plain string, not an FK — see
    Relationship model docstring) are left as-is: they simply resolve to
    nothing on the next traversal, the same graceful-degradation behavior
    assemble_context already has for any relationship whose target doesn't
    exist, rather than a cascading delete reaching across other objects'
    config.
    """
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)

    insight_result = await session.execute(
        select(Insight.id).where(
            Insight.context_object_id == context_object_id, Insight.tenant_id == tenant_id
        ).limit(1)
    )
    if insight_result.scalar() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Context Object has Insights generated against it — those aren't deleted automatically",
        )

    await session.execute(
        delete(Relationship).where(
            Relationship.context_object_id == context_object_id, Relationship.tenant_id == tenant_id
        )
    )
    await session.execute(
        delete(ContextObjectAttribute).where(
            ContextObjectAttribute.context_object_id == context_object_id,
            ContextObjectAttribute.tenant_id == tenant_id,
        )
    )
    await session.execute(
        delete(IdentityField).where(
            IdentityField.context_object_id == context_object_id, IdentityField.tenant_id == tenant_id
        )
    )
    await session.delete(context_object)
    await session.commit()


class ContextObjectUpdate(BaseModel):
    """
    Edit a Context Object's name and/or identity_key. source_type/source_id
    are deliberately not editable here — same reasoning as Connector.type:
    Relationships already built against this object assume a specific
    source; changing it out from under them would silently break traversal
    instead of failing loudly. Delete and recreate if the source itself
    needs to change.

    review_role_label sets/clears who owns Insights that cite this object
    type (see ContextObject model docstring — stakeholder routing, not
    validated against the Role catalog for the same reason
    TransitionRule.approver_role isn't). self_reasoning_prompt sets/clears
    the instruction used for a same-record Insight (see
    generate_self_insight_endpoint). Both follow the same convention: pass
    an empty string to clear, omit the field to leave it unchanged.
    """
    name: str | None = None
    identity_key: str | None = None
    review_role_label: str | None = None
    self_reasoning_prompt: str | None = None


@router.patch("/{context_object_id}", response_model=ContextObjectResponse)
async def update_context_object(
    context_object_id: int,
    request: ContextObjectUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Rename and/or change identity_key. A new identity_key is revalidated
    against the object's current source exactly like creation — it must
    still be a real field/attribute, not an arbitrary string.

    Renaming cascades: `Relationship.related_object_name` is a plain string
    that must match a ContextObject.name (not FK'd — see Relationship
    docstring), so every *other* Context Object's relationship pointing at
    this one by its old name is updated to the new name in the same
    transaction. Without this, a rename would silently break traversal for
    anything already pointing here — exactly the class of failure this
    codebase treats as unacceptable (see CLAUDE.md's non-negotiable rule
    about traversal never failing silently).
    """
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)

    if request.identity_key is not None:
        valid_keys = await _get_valid_identity_keys(
            session,
            context_object.source_type,
            context_object.source_id,
            tenant_id,
            context_object.source_object_type,
        )
        if request.identity_key not in valid_keys:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"identity_key {request.identity_key!r} is not a field/attribute of this source. "
                f"Available: {sorted(valid_keys)}",
            )
        context_object.identity_key = request.identity_key

    if request.name is not None and request.name != context_object.name:
        old_name = context_object.name
        context_object.name = request.name
        await session.execute(
            update(Relationship)
            .where(Relationship.tenant_id == tenant_id, Relationship.related_object_name == old_name)
            .values(related_object_name=request.name)
        )

    if request.review_role_label is not None:
        context_object.review_role_label = request.review_role_label or None

    if request.self_reasoning_prompt is not None:
        context_object.self_reasoning_prompt = request.self_reasoning_prompt or None

    await session.commit()
    await session.refresh(context_object)
    return context_object


@router.get("/{context_object_id}/available-attributes", response_model=list[str])
async def get_available_context_object_attributes(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Every field/attribute the source (Application or Connector) makes available — same set identity_key is validated against."""
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)
    valid = await _get_valid_identity_keys(
        session,
        context_object.source_type,
        context_object.source_id,
        tenant_id,
        context_object.source_object_type,
    )
    return sorted(valid)


class ContextObjectAttributeInput(BaseModel):
    attribute_name: str
    description: str | None = None


class ContextObjectAttributeResponse(BaseModel):
    attribute_name: str
    description: str | None

    class Config:
        from_attributes = True


class ContextObjectAttributesUpdate(BaseModel):
    """Replace this Context Object's full attribute selection in one call — matches a checkbox+description-list UI, not incremental add/remove."""
    attributes: list[ContextObjectAttributeInput]


@router.get("/{context_object_id}/attributes", response_model=list[ContextObjectAttributeResponse])
async def list_context_object_attributes(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """The attributes currently selected for this Context Object's reasoning, with their descriptions."""
    await _get_context_object_or_404(session, context_object_id, tenant_id)
    result = await session.execute(
        select(ContextObjectAttribute).where(
            ContextObjectAttribute.context_object_id == context_object_id,
            ContextObjectAttribute.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.put("/{context_object_id}/attributes", response_model=list[ContextObjectAttributeResponse])
async def set_context_object_attributes(
    context_object_id: int,
    request: ContextObjectAttributesUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Set which attributes matter for this Context Object's reasoning, each
    with an optional description — an opt-in curation layer (see
    ContextObjectAttribute docstring: empty selection means "no additional
    narrowing," not "expose nothing"). Rejects any name not actually
    available from the source (400, not a silent no-op).

    When an attribute has no description and the source is an Application,
    pre-fills it from that field's FieldDefinition.extraction_prompt if one
    exists — admin-written guidance about the field is a reasonable
    starting point for what it means, even though it was originally written
    for extraction rather than reasoning. No equivalent exists for
    connector-backed fields (nothing to pull from simulated fixture data,
    unlike a real API's schema metadata), so those stay blank until an
    admin writes one.
    """
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)
    valid = await _get_valid_identity_keys(
        session,
        context_object.source_type,
        context_object.source_id,
        tenant_id,
        context_object.source_object_type,
    )

    names = [a.attribute_name for a in request.attributes]
    invalid = set(names) - valid
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Not available from this source: {sorted(invalid)}",
        )

    extraction_prompts: dict[str, str] = {}
    if context_object.source_type == "application":
        fields_result = await session.execute(
            select(FieldDefinition.field_name, FieldDefinition.extraction_prompt).where(
                FieldDefinition.application_id == context_object.source_id,
                FieldDefinition.tenant_id == tenant_id,
            )
        )
        extraction_prompts = {name: prompt for name, prompt in fields_result.all() if prompt}

    await session.execute(
        delete(ContextObjectAttribute).where(
            ContextObjectAttribute.context_object_id == context_object_id,
            ContextObjectAttribute.tenant_id == tenant_id,
        )
    )
    session.add_all(
        [
            ContextObjectAttribute(
                tenant_id=tenant_id,
                context_object_id=context_object_id,
                attribute_name=attr.attribute_name,
                description=attr.description or extraction_prompts.get(attr.attribute_name),
            )
            for attr in request.attributes
        ]
    )
    await session.commit()

    result = await session.execute(
        select(ContextObjectAttribute).where(ContextObjectAttribute.context_object_id == context_object_id)
    )
    return result.scalars().all()


class IdentityFieldCreate(BaseModel):
    """Mark a field as representing a person. field_name is validated against the source's real schema, same rule as identity_key/attributes."""
    field_name: str
    role_label: str


class IdentityFieldResponse(BaseModel):
    id: int
    tenant_id: int
    context_object_id: int
    field_name: str
    role_label: str

    class Config:
        from_attributes = True


@router.post(
    "/{context_object_id}/identity-fields",
    response_model=IdentityFieldResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_identity_field(
    context_object_id: int,
    request: IdentityFieldCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Mark a field as an identity field — who to notify/approve, distinct
    from identity_key (see IdentityField model docstring). field_name must
    be a real field/attribute of this object's source, same
    `_get_valid_identity_keys` check identity_key and
    ContextObjectAttribute already use — an identity field pointing at a
    field that doesn't exist could never resolve to anyone.
    """
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)
    valid = await _get_valid_identity_keys(
        session,
        context_object.source_type,
        context_object.source_id,
        tenant_id,
        context_object.source_object_type,
    )
    if request.field_name not in valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{request.field_name!r} is not a field/attribute of this source. Available: {sorted(valid)}",
        )

    identity_field = IdentityField(
        tenant_id=tenant_id,
        context_object_id=context_object_id,
        field_name=request.field_name,
        role_label=request.role_label,
    )
    session.add(identity_field)
    await session.commit()
    await session.refresh(identity_field)

    return identity_field


@router.get("/{context_object_id}/identity-fields", response_model=list[IdentityFieldResponse])
async def list_identity_fields(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    await _get_context_object_or_404(session, context_object_id, tenant_id)
    result = await session.execute(
        select(IdentityField).where(
            IdentityField.context_object_id == context_object_id, IdentityField.tenant_id == tenant_id
        )
    )
    return result.scalars().all()


@identity_fields_router.delete("/{identity_field_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_identity_field(
    identity_field_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    result = await session.execute(
        select(IdentityField).where(IdentityField.id == identity_field_id, IdentityField.tenant_id == tenant_id)
    )
    identity_field = result.scalar()
    if identity_field is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Identity field not found")
    await session.delete(identity_field)
    await session.commit()


@router.get("/{context_object_id}/identity-fields/{identity_field_id}/resolve")
async def resolve_identity_field_endpoint(
    context_object_id: int,
    identity_field_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Resolve one identity field against one real record — e.g. take
    Vendor_Contract's `escalation_contact` value on a specific contract and
    try to match it to a real person. Always returns a result: `resolved`
    is null (not an error) when the value has no directory match, since an
    external contact legitimately won't be in this tenant's own employee
    directory (see app/services/identity.py).
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    result = await session.execute(
        select(IdentityField).where(
            IdentityField.id == identity_field_id,
            IdentityField.context_object_id == context_object_id,
            IdentityField.tenant_id == tenant_id,
        )
    )
    identity_field = result.scalar()
    if identity_field is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Identity field not found")

    source_record = await _get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    )
    field_value = source_record.get(identity_field.field_name)
    if field_value is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Field {identity_field.field_name!r} is not present on this record",
        )

    resolved = await resolve_identity(field_value)

    return {
        "role_label": identity_field.role_label,
        "field_name": identity_field.field_name,
        "raw_value": field_value,
        "resolved": resolved,
    }


class RelationshipCreate(BaseModel):
    """
    Define one relationship from this Context Object to another (named, not
    ID-referenced — see Relationship docstring). This is the human-authored
    path: confirmed_at is always null on creation regardless of what's
    passed here, and suggested_by/confidence are not accepted from the
    client — they're always "admin"/null for a relationship created this
    way. The separate AI-suggestion path (a later task) is the only thing
    that ever sets suggested_by="ai" or a confidence score, precisely so a
    client can't fake that a suggestion came from the AI to bypass scrutiny.
    """
    related_object_name: str
    join_condition: str
    traverse_condition: str | None = None
    reasoning_prompt: str | None = None


class RelationshipUpdate(BaseModel):
    """
    Edit an existing relationship's reasoning_prompt and/or join_condition.
    Both are omittable independently — omitted means "leave unchanged,"
    not "clear it" (unlike ContextObjectUpdate.review_role_label, there's
    no legitimate reason to blank either of these out, so there's no
    empty-string-clears convention here).
    """
    reasoning_prompt: str | None = None
    join_condition: str | None = None


class RelationshipResponse(BaseModel):
    """Relationship response."""
    id: int
    tenant_id: int
    context_object_id: int
    related_object_name: str
    join_condition: str
    traverse_condition: str | None
    confirmed_at: datetime | None
    suggested_by: str
    confidence: float | None
    reasoning_prompt: str | None

    class Config:
        from_attributes = True


@router.post(
    "/{context_object_id}/relationships",
    response_model=RelationshipResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_relationship(
    context_object_id: int,
    request: RelationshipCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add a relationship to a Context Object. Always created unconfirmed
    (confirmed_at=null) — even a relationship an Admin just typed in by
    hand doesn't traverse until it's explicitly confirmed via a separate
    call. See Relationship model docstring for why this has no exceptions.
    """
    await _get_context_object_or_404(session, context_object_id, tenant_id)

    relationship = Relationship(
        tenant_id=tenant_id,
        context_object_id=context_object_id,
        related_object_name=request.related_object_name,
        join_condition=request.join_condition,
        traverse_condition=request.traverse_condition,
        reasoning_prompt=request.reasoning_prompt,
        suggested_by="admin",
    )
    session.add(relationship)
    await session.commit()
    await session.refresh(relationship)

    return relationship


@relationships_router.patch("/{relationship_id}", response_model=RelationshipResponse)
async def update_relationship(
    relationship_id: int,
    request: RelationshipUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Edit a relationship's reasoning_prompt — what to check using this
    connection (e.g. "flag if unit_price differs from the contract's
    negotiated rate") — and/or its join_condition, e.g. when the target's
    real field names change (a Context Object got repointed to a different
    source with different field names) and the relationship can't simply
    be deleted and recreated because an Insight already has a hard FK to
    it (Insight.relationship_id). Works on any relationship regardless of
    confirmed_at or suggested_by: editing either field is a separate
    decision from confirming a relationship is safe to traverse.
    """
    result = await session.execute(
        select(Relationship).where(
            Relationship.id == relationship_id, Relationship.tenant_id == tenant_id
        )
    )
    relationship = result.scalar()
    if relationship is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")

    if request.reasoning_prompt is not None:
        relationship.reasoning_prompt = request.reasoning_prompt
    if request.join_condition is not None:
        relationship.join_condition = request.join_condition
    await session.commit()
    await session.refresh(relationship)

    return relationship


@router.get("/{context_object_id}/sample-records")
async def get_sample_records(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    This Context Object's real records, intact (not flattened for AI
    scoring) — answers "what does this object actually contain" for the
    Admin detail page, distinct from its relationships (what it connects
    to). Each application-sourced record carries `_instance_id`/`_state`;
    connector-sourced records are the raw fixture record shape.
    """
    context_object = await _get_context_object_or_404(session, context_object_id, tenant_id)
    return await sample_context_object_records(session, context_object)


@router.get("/{context_object_id}/relationships", response_model=list[RelationshipResponse])
async def list_relationships(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List every relationship owned by this Context Object, confirmed or not — used by the Admin detail page."""
    await _get_context_object_or_404(session, context_object_id, tenant_id)

    result = await session.execute(
        select(Relationship).where(
            Relationship.context_object_id == context_object_id,
            Relationship.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


async def _get_source_record_for_context_object(
    session: AsyncSession,
    source: ContextObject,
    tenant_id: int,
    instance_id: int | None,
    record_id: str | None,
) -> dict:
    """
    Resolve `source_record` for either source_type: `instance_id` (an
    ApplicationInstance id) when source_type="application", `record_id` (a
    connector's own natural id, e.g. "INC0010142") when
    source_type="connector". 400s with a clear message if the wrong one (or
    neither) was supplied for this object's actual source_type, 404s if the
    record itself doesn't exist.
    """
    if source.source_type == "application":
        if instance_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="instance_id is required for an application-backed Context Object",
            )
        return await _get_source_record(session, source, instance_id, tenant_id)
    elif source.source_type == "connector":
        if record_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="record_id is required for a connector-backed Context Object",
            )
        record = await get_connector_source_record(session, source, record_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No record {record_id!r} found for this Context Object's Connector",
            )
        return record
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported source_type {source.source_type!r}"
    )


@router.get("/{context_object_id}/relationships/{relationship_id}/preview")
async def preview_relationship_traversal(
    context_object_id: int,
    relationship_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Run `traverse_relationship` for real, against one specific real record of
    this Context Object — `instance_id` (an ApplicationInstance id) for an
    application-backed object, `record_id` (the connector's own natural id)
    for a connector-backed one — so the Admin UI can show what a
    relationship actually resolves to, not just its definition.

    400s (not 500s) on an unconfirmed relationship — that's an expected,
    recoverable state for a UI to show ("confirm it first"), not a server
    error — by catching UnconfirmedRelationshipError at this one boundary
    rather than letting it propagate as a generic 500.
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    relationship = await _get_relationship_or_404(session, context_object_id, relationship_id, tenant_id)
    source_record = await _get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    )

    try:
        records = await traverse_relationship(session, relationship, source_record)
    except UnconfirmedRelationshipError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This relationship isn't confirmed yet — confirm it before previewing",
        )

    return {"source_record": source_record, "related_records": records}


@router.get("/{context_object_id}/relationships/{relationship_id}/estimate-prompt")
async def estimate_relationship_prompt(
    context_object_id: int,
    relationship_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Estimated input token size for testing this relationship's prompt
    against one real record — computed without calling the LLM (see
    app.services.reasoning.estimate_check_tokens, the same real-prompt-
    assembly logic the reasoning sweep's own estimate uses). Shown next
    to the "Test prompt" button so an Admin can see roughly what clicking
    it will cost before it actually calls the LLM.

    `estimated_input_tokens` is None (not an error) when there's nothing
    to estimate yet — no reasoning_prompt written, or the relationship
    isn't confirmed — mirroring the same conditions test_relationship_prompt
    itself 400s on, just surfaced as "no estimate available" rather than
    blocking anything.
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    relationship = await _get_relationship_or_404(session, context_object_id, relationship_id, tenant_id)
    tokens = await estimate_check_tokens(session, tenant_id, source, relationship, instance_id, record_id)
    return {"estimated_input_tokens": tokens}


@router.post("/{context_object_id}/relationships/{relationship_id}/test-prompt")
async def test_relationship_prompt(
    context_object_id: int,
    relationship_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Test a relationship's reasoning_prompt against one real record's real
    data, in one action: traverses to get the related record(s) (same as
    preview), assembles every *other* confirmed relationship's data too
    (see app/services/context_objects.py's assemble_context — this is the
    Section 4 "context assembly" step), then sends the prompt + all of it
    to the tenant's LLM and returns its plain-text answer. `instance_id`
    (application-backed) or `record_id` (connector-backed) picks which real
    record to reason from — see `_get_source_record_for_context_object`.
    Still a scoped dry-run, not the full pipeline — see
    app/services/reasoning.py for what this deliberately doesn't do yet
    (structured citations, Python re-verification, Insight persistence).
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    relationship = await _get_relationship_or_404(session, context_object_id, relationship_id, tenant_id)
    if not relationship.reasoning_prompt:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Write a reasoning prompt for this relationship first",
        )
    source_record = await _get_source_record_for_context_object(
        session, source, tenant_id, instance_id, record_id
    )

    try:
        related_records = await traverse_relationship(session, relationship, source_record)
    except UnconfirmedRelationshipError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This relationship isn't confirmed yet — confirm it before testing",
        )

    additional_context = await assemble_context(session, source, source_record)

    source_descriptions = await get_context_object_attribute_descriptions(session, source.id, tenant_id)
    target_result = await session.execute(
        select(ContextObject).where(
            ContextObject.tenant_id == tenant_id, ContextObject.name == relationship.related_object_name
        )
    )
    target = target_result.scalar()
    related_descriptions = (
        await get_context_object_attribute_descriptions(session, target.id, tenant_id) if target else {}
    )

    result = await test_reasoning_prompt(
        session,
        tenant_id,
        source.source_id if source.source_type == "application" else None,
        instance_id if source.source_type == "application" else None,
        relationship,
        source_record,
        related_records,
        source_descriptions,
        related_descriptions,
        additional_context,
    )

    return {
        "answer": result.answer,
        "related_records": related_records,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
    }


@router.post("/{context_object_id}/relationships/{relationship_id}/generate-insight")
async def generate_insight_endpoint(
    context_object_id: int,
    relationship_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    The real Insight pipeline (see TASKS.md Section 4): assembles context
    (this relationship's related record(s) plus every other confirmed
    relationship's data), calls the LLM for a structured, cited claim, then
    independently re-verifies every citation and any claimed computation
    against real data before persisting anything.

    Always returns the outcome, verified or not — a rejected draft is
    reported with why it failed, not silently dropped, so an admin can see
    when the LLM's raw output didn't hold up rather than wondering why
    nothing happened. Only a verified draft is ever written as a real
    `Insight` row.
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    relationship = await _get_relationship_or_404(session, context_object_id, relationship_id, tenant_id)

    result = await generate_verified_insight(
        session, tenant_id, source, relationship, instance_id, record_id
    )

    if result.reason == "no_reasoning_prompt":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Write a reasoning prompt for this relationship first",
        )
    if result.reason == "unconfirmed_relationship":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This relationship isn't confirmed yet — confirm it before generating an Insight",
        )
    if result.reason == "no_llm_provider":
        return {
            "verified": False,
            "reason": "No LLM provider configured for this tenant yet — set one in Admin → Settings.",
        }
    if result.insight is None:
        return {"verified": False, "reason": result.reason, "draft": result.draft}

    return {"verified": True, "insight": await to_insight_response(session, tenant_id, result.insight)}


@router.post("/{context_object_id}/generate-self-insight")
async def generate_self_insight_endpoint(
    context_object_id: int,
    instance_id: int | None = None,
    record_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Same verified-Insight pipeline as generate_insight_endpoint, but for a
    check that compares fields on the *source's own record* — e.g. a
    Software License's seat_count vs. seats_active — instead of across a
    confirmed Relationship. Uses ContextObject.self_reasoning_prompt
    instead of a Relationship.reasoning_prompt, and generate_insight_draft
    with related_object_name=None/related_records=[] (that function
    doesn't know or care whether a Relationship was involved — see its
    docstring). additional_context (every *other* confirmed relationship's
    data) is still assembled and passed, so a self-check can still see
    sibling relationship data if the reasoning_prompt calls for it — no
    reason to blind it just because this particular check itself doesn't
    need a related record.

    400s if self_reasoning_prompt isn't set — same "write a prompt first"
    gate generate_insight_endpoint has for reasoning_prompt.
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)

    result = await generate_verified_insight(session, tenant_id, source, None, instance_id, record_id)

    if result.reason == "no_reasoning_prompt":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Write a self-reasoning prompt for this Context Object first",
        )
    if result.reason == "no_llm_provider":
        return {
            "verified": False,
            "reason": "No LLM provider configured for this tenant yet — set one in Admin → Settings.",
        }
    if result.insight is None:
        return {"verified": False, "reason": result.reason, "draft": result.draft}

    return {"verified": True, "insight": await to_insight_response(session, tenant_id, result.insight)}


class InsightResolutionTriggerCreate(BaseModel):
    """
    Define an auto-create rule: when an Insight generated from this
    Context Object gets resolved (never disputed — see
    InsightResolutionTrigger model docstring), create an instance of
    whatever target_context_object_id wraps. field_mapping values are not
    validated against real fields/citations at creation time — same
    lenient convention as InstanceCreationTrigger.field_mapping — since a
    citation's real field vocabulary depends on which Insight ends up
    firing this, not something fixed at config time.
    """
    target_context_object_id: int
    field_mapping: dict[str, str]


class InsightResolutionTriggerResponse(BaseModel):
    """Insight resolution trigger response."""
    id: int
    tenant_id: int
    source_context_object_id: int
    target_context_object_id: int
    field_mapping: dict[str, str]
    created_at: datetime

    class Config:
        from_attributes = True


@router.post(
    "/{context_object_id}/insight-triggers",
    response_model=InsightResolutionTriggerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_insight_resolution_trigger(
    context_object_id: int,
    request: InsightResolutionTriggerCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Add an auto-create rule to this Context Object. target_context_object_id
    is validated as a real Context Object in this tenant — it may wrap
    either an Application or a Connector (see InsightResolutionTrigger's
    docstring for what each means at execution time).
    """
    await _get_context_object_or_404(session, context_object_id, tenant_id)
    await _get_context_object_or_404(session, request.target_context_object_id, tenant_id)

    trigger = InsightResolutionTrigger(
        tenant_id=tenant_id,
        source_context_object_id=context_object_id,
        target_context_object_id=request.target_context_object_id,
        field_mapping=request.field_mapping,
    )
    session.add(trigger)
    await session.commit()
    await session.refresh(trigger)

    return trigger


@router.get("/{context_object_id}/insight-triggers", response_model=list[InsightResolutionTriggerResponse])
async def list_insight_resolution_triggers(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """List this Context Object's auto-create-on-resolve rules."""
    await _get_context_object_or_404(session, context_object_id, tenant_id)
    result = await session.execute(
        select(InsightResolutionTrigger).where(
            InsightResolutionTrigger.source_context_object_id == context_object_id,
            InsightResolutionTrigger.tenant_id == tenant_id,
        )
    )
    return result.scalars().all()


@router.delete(
    "/{context_object_id}/insight-triggers/{trigger_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_insight_resolution_trigger(
    context_object_id: int,
    trigger_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Remove an auto-create-on-resolve rule."""
    result = await session.execute(
        select(InsightResolutionTrigger).where(
            InsightResolutionTrigger.id == trigger_id,
            InsightResolutionTrigger.source_context_object_id == context_object_id,
            InsightResolutionTrigger.tenant_id == tenant_id,
        )
    )
    trigger = result.scalar()
    if trigger is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trigger not found")

    await session.delete(trigger)
    await session.commit()


class ExternalWriteAttemptResponse(BaseModel):
    """External write attempt response."""
    id: int
    tenant_id: int
    target_context_object_id: int
    trigger_type: str
    trigger_id: int
    payload: dict[str, str]
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


@router.get(
    "/{context_object_id}/external-write-attempts",
    response_model=list[ExternalWriteAttemptResponse],
)
async def list_external_write_attempts(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    List attempts to write into this (connector-backed) Context Object via
    a trigger — newest first. Every real integration is stubbed today (see
    app/connectors/writer.py), so every row here has status="stubbed" and
    nothing was actually sent; this is what makes a connector-backed
    trigger firing verifiable without one.
    """
    await _get_context_object_or_404(session, context_object_id, tenant_id)
    result = await session.execute(
        select(ExternalWriteAttempt)
        .where(
            ExternalWriteAttempt.target_context_object_id == context_object_id,
            ExternalWriteAttempt.tenant_id == tenant_id,
        )
        .order_by(ExternalWriteAttempt.created_at.desc())
    )
    return result.scalars().all()


@router.post(
    "/{context_object_id}/relationships/suggest",
    response_model=list[RelationshipResponse],
    status_code=status.HTTP_201_CREATED,
)
async def suggest_relationships(
    context_object_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Propose relationships from this Context Object to every other Context
    Object in the tenant, by sampling both sides' real field data and
    scoring value overlap (see app/services/relationship_suggestions.py) —
    the admin doesn't hand-author a join_condition for these, the way they
    do for POST .../relationships.

    Persists one Relationship row per candidate that clears the confidence
    threshold, always with confirmed_at=null and suggested_by="ai" — inert
    until a human confirms, identical to CLAUDE.md's non-negotiable rule for
    a hand-authored relationship. Skips any target this object already has
    a relationship to (confirmed or not), so calling this again doesn't
    create duplicate suggestions for an already-decided pair.
    """
    source = await _get_context_object_or_404(session, context_object_id, tenant_id)
    source_samples = await sample_context_object_fields(session, source)

    existing_result = await session.execute(
        select(Relationship.related_object_name).where(Relationship.context_object_id == context_object_id)
    )
    already_related = set(existing_result.scalars().all())

    candidates_result = await session.execute(
        select(ContextObject).where(
            ContextObject.tenant_id == tenant_id,
            ContextObject.id != context_object_id,
        )
    )
    candidates = [c for c in candidates_result.scalars().all() if c.name not in already_related]

    created = []
    for target in candidates:
        target_samples = await sample_context_object_fields(session, target)
        match = suggest_best_match(source_samples, target_samples)
        if match is None:
            continue
        source_field, target_field, confidence = match
        relationship = Relationship(
            tenant_id=tenant_id,
            context_object_id=context_object_id,
            related_object_name=target.name,
            join_condition=f"{source.name.lower()}.{source_field} = {target.name.lower()}.{target_field}",
            traverse_condition="always",
            suggested_by="ai",
            confidence=confidence,
        )
        session.add(relationship)
        created.append(relationship)

    await session.commit()
    for relationship in created:
        await session.refresh(relationship)

    return created


@relationships_router.patch("/{relationship_id}/confirm", response_model=RelationshipResponse)
async def confirm_relationship(
    relationship_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Confirm a relationship — the one explicit human action required before
    `traverse_relationship()` will do anything (see its guard). Sets
    confirmed_at to now; nothing about suggested_by or confidence changes
    what this does — origin and confidence never substitute for this call.
    """
    result = await session.execute(
        select(Relationship).where(
            Relationship.id == relationship_id, Relationship.tenant_id == tenant_id
        )
    )
    relationship = result.scalar()
    if relationship is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")

    relationship.confirmed_at = datetime.utcnow()
    await session.commit()
    await session.refresh(relationship)

    return relationship


@relationships_router.delete("/{relationship_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_relationship(
    relationship_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Delete a relationship — e.g. removing a misconfigured or no-longer-needed one, confirmed or not."""
    result = await session.execute(
        select(Relationship).where(
            Relationship.id == relationship_id, Relationship.tenant_id == tenant_id
        )
    )
    relationship = result.scalar()
    if relationship is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")

    await session.delete(relationship)
    await session.commit()
