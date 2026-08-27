"""Connector routes (EP1) — connected external systems that supply data to Context Objects."""
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, select

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, model_validator

from app.auth import get_tenant_id
from app.connectors.mock import MockConnector
from app.db import AsyncSession, get_session
from app.models import Connector, ConnectorAttribute
from app.services.context_objects import CONNECTOR_TYPE_REGISTRY

router = APIRouter(prefix="/connectors", tags=["connectors"])

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_TEST_RECORD_LIMIT = 3


def _get_object_type_entry(connector: Connector, object_type: str) -> dict | None:
    """Resolve (connector.type, object_type) to its {label, fixture_path} entry, or None if either isn't recognized."""
    system = CONNECTOR_TYPE_REGISTRY.get(connector.type)
    if system is None:
        return None
    return system["object_types"].get(object_type)


async def _load_available_attributes(connector: Connector, object_type: str) -> list[str]:
    """Every attribute name this connector's underlying fixture exposes for one object type, in first-seen order — the picker's source list."""
    entry = _get_object_type_entry(connector, object_type)
    if entry is None:
        return []
    mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / entry["fixture_path"], object_type)
    records = await mock_connector.fetch_records(object_type)
    seen: list[str] = []
    seen_set: set[str] = set()
    for record in records:
        for key in record.keys():
            if key not in seen_set:
                seen_set.add(key)
                seen.append(key)
    return seen


async def _get_connector_or_404(session: AsyncSession, connector_id: int, tenant_id: int) -> Connector:
    """Fetch a Connector scoped to the caller's tenant, or raise 404."""
    result = await session.execute(
        select(Connector).where(Connector.id == connector_id, Connector.tenant_id == tenant_id)
    )
    connector = result.scalar()
    if connector is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    return connector


def _get_object_type_or_400(connector: Connector, object_type: str) -> dict:
    """Resolve and validate object_type against this Connector's system, or 400 with the real valid list."""
    system = CONNECTOR_TYPE_REGISTRY.get(connector.type)
    if system is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown connector type {connector.type!r}")
    entry = system["object_types"].get(object_type)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"object_type must be one of {sorted(system['object_types'])} for a {connector.type!r} connector",
        )
    return entry


class ConnectorCreate(BaseModel):
    """
    Create a Connector. `type` identifies the system/credential and must
    be one of the known simulated systems (see CONNECTOR_TYPE_REGISTRY) —
    for this POC that means "backed by fixture files", not a live OAuth/
    API integration (see Connector model docstring). `name` is the
    admin's own label (e.g. "ServiceNow - IT Ops"), so a tenant can have
    more than one Connector of the same type. Which object type(s) this
    Connector is actually used for is chosen later, per Context Object —
    not at Connector creation, since one Connector/credential can back
    several.
    """
    name: str
    type: str

    @model_validator(mode="after")
    def _validate_type(self):
        if self.type not in CONNECTOR_TYPE_REGISTRY:
            raise ValueError(f"type must be one of {sorted(CONNECTOR_TYPE_REGISTRY)}")
        return self


class ConnectorUpdate(BaseModel):
    """Rename a Connector. `type` is deliberately not editable here — Context Objects may already
    depend on it resolving to a specific system; changing it out from under them
    would silently break traversal rather than fail loudly, so it's create-only for now."""
    name: str


class ConnectorResponse(BaseModel):
    id: int
    tenant_id: int
    name: str
    type: str
    created_at: datetime

    class Config:
        from_attributes = True


@router.get("/types")
async def list_connector_types():
    """
    Available connector systems and the object type(s) each makes
    available — lets the Admin UI build a two-step picker (system, then
    object type) without hardcoding the list, and is upfront that these
    are fixture-backed, not live connections.
    """
    return [
        {
            "type": key,
            "label": system["label"],
            "object_types": [
                {"key": ot_key, "label": ot_entry["label"]}
                for ot_key, ot_entry in system["object_types"].items()
            ],
        }
        for key, system in CONNECTOR_TYPE_REGISTRY.items()
    ]


@router.post("", response_model=ConnectorResponse, status_code=status.HTTP_201_CREATED)
async def create_connector(
    request: ConnectorCreate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    connector = Connector(tenant_id=tenant_id, name=request.name, type=request.type)
    session.add(connector)
    await session.commit()
    await session.refresh(connector)
    return connector


@router.get("", response_model=list[ConnectorResponse])
async def list_connectors(
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    result = await session.execute(select(Connector).where(Connector.tenant_id == tenant_id))
    return result.scalars().all()


@router.get("/{connector_id}", response_model=ConnectorResponse)
async def get_connector(
    connector_id: int,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Fetch a single Connector — used by the Admin detail page."""
    return await _get_connector_or_404(session, connector_id, tenant_id)


@router.patch("/{connector_id}", response_model=ConnectorResponse)
async def update_connector(
    connector_id: int,
    request: ConnectorUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """Rename a Connector."""
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    connector.name = request.name
    await session.commit()
    await session.refresh(connector)
    return connector


@router.get("/{connector_id}/available-attributes", response_model=list[str])
async def get_available_attributes(
    connector_id: int,
    object_type: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Every attribute name this Connector's underlying source exposes for
    one object type — for a real integration this would come from the
    external API's schema/metadata endpoint; for this POC it's
    introspected from the fixture file, since that's genuinely what
    stands in for "what Salesforce says is available." This is the
    picker's source list, not what's actually selected — see GET
    .../attributes for that. 400s if object_type isn't valid for this
    Connector's system.
    """
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    _get_object_type_or_400(connector, object_type)
    return await _load_available_attributes(connector, object_type)


class ConnectorAttributesUpdate(BaseModel):
    """Replace this Connector's full attribute selection *for one object type* in one call — matches a checkbox-list UI, not incremental add/remove."""
    attribute_names: list[str]


@router.get("/{connector_id}/attributes", response_model=list[str])
async def list_connector_attributes(
    connector_id: int,
    object_type: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """The attributes currently selected for this Connector's object_type — what a Context Object reading that object type will actually see."""
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    _get_object_type_or_400(connector, object_type)
    result = await session.execute(
        select(ConnectorAttribute.attribute_name).where(
            ConnectorAttribute.connector_id == connector_id,
            ConnectorAttribute.tenant_id == tenant_id,
            ConnectorAttribute.object_type == object_type,
        )
    )
    return result.scalars().all()


@router.put("/{connector_id}/attributes", response_model=list[str])
async def set_connector_attributes(
    connector_id: int,
    object_type: str,
    request: ConnectorAttributesUpdate,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Set which attributes this Connector reads for one object_type — EP1's
    counterpart to defining an Application's FieldDefinitions, scoped per
    object type since e.g. Salesforce Cases and Deals don't share a field
    vocabulary. Rejects any name that isn't actually available from the
    source (400, not a silent no-op) so a typo doesn't quietly configure a
    dead attribute. Replaces the full selection for this object_type only
    — a different object_type's selection on the same Connector is
    untouched, matching a per-object-type checkbox-list UI.
    """
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    _get_object_type_or_400(connector, object_type)
    available = set(await _load_available_attributes(connector, object_type))
    invalid = set(request.attribute_names) - available
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Not available from this connector: {sorted(invalid)}",
        )

    await session.execute(
        delete(ConnectorAttribute).where(
            ConnectorAttribute.connector_id == connector_id,
            ConnectorAttribute.tenant_id == tenant_id,
            ConnectorAttribute.object_type == object_type,
        )
    )
    session.add_all(
        [
            ConnectorAttribute(
                tenant_id=tenant_id, connector_id=connector_id, object_type=object_type, attribute_name=name
            )
            for name in request.attribute_names
        ]
    )
    await session.commit()

    result = await session.execute(
        select(ConnectorAttribute.attribute_name).where(
            ConnectorAttribute.connector_id == connector_id, ConnectorAttribute.object_type == object_type
        )
    )
    return result.scalars().all()


@router.post("/{connector_id}/test")
async def test_connector(
    connector_id: int,
    object_type: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Confirm the connector actually resolves to real data for one
    object_type, filtered to just its selected attributes — an on-demand
    action (like "Test extraction" for Applications), not a standing list
    of every record. 400s if nothing's been selected yet for this
    object_type, since there'd be nothing meaningful to show.
    """
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    entry = _get_object_type_or_400(connector, object_type)

    attrs_result = await session.execute(
        select(ConnectorAttribute.attribute_name).where(
            ConnectorAttribute.connector_id == connector_id,
            ConnectorAttribute.tenant_id == tenant_id,
            ConnectorAttribute.object_type == object_type,
        )
    )
    selected = set(attrs_result.scalars().all())
    if not selected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one attribute before testing this connector",
        )

    mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / entry["fixture_path"], object_type)
    records = await mock_connector.fetch_records(object_type, limit=_TEST_RECORD_LIMIT)
    filtered = [{k: v for k, v in r.items() if k in selected} for r in records]

    return {"success": True, "sample_records": filtered}


@router.get("/{connector_id}/browse")
async def browse_connector_records(
    connector_id: int,
    object_type: str,
    session: AsyncSession = Depends(get_session),
    tenant_id: int = Depends(get_tenant_id),
):
    """
    Every record this connector's underlying mock API would return for
    one object_type, with every raw field — not the `_TEST_RECORD_LIMIT`-
    capped, selected-attributes-only view /test gives. That endpoint
    answers "is this connector correctly wired to what I've configured";
    this one answers "what does the underlying system's data actually
    look like," for demoing/inspecting a connector's realism independent
    of which fields happen to be selected for reasoning yet.
    """
    connector = await _get_connector_or_404(session, connector_id, tenant_id)
    entry = _get_object_type_or_400(connector, object_type)

    mock_connector = MockConnector.from_fixture_file(_REPO_ROOT / entry["fixture_path"], object_type)
    records = await mock_connector.fetch_records(object_type)

    return {"object_type": object_type, "records": records}
