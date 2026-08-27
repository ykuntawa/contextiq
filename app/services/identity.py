"""
Identity field resolution — resolving an IdentityField's raw value
(typically an email or name) to a real person, for stakeholder routing
(who to notify/approve — a later task). See CLAUDE.md: distinct from
`ContextObject.identity_key`, which links records across sources for the
same real-world entity, not a person to contact.
"""
from pathlib import Path

from app.connectors.mock import MockConnector
from app.services.context_objects import CONNECTOR_TYPE_REGISTRY

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# The stand-in "directory sync" this POC simulates (CLAUDE.md: role
# resolution can come from a directory sync, e.g. Workday, or be set
# manually). Reuses the exact same fixture registry Connectors already use
# — Workday-as-a-connector-type and Workday-as-a-directory are the same
# underlying data, not two hardcoded fixture paths to keep in sync.
_DIRECTORY_CONNECTOR_TYPE = "workday"
_DIRECTORY_OBJECT_TYPE = "employee"


async def resolve_identity(field_value: str) -> dict | None:
    """
    Resolve a field value to a real person by exact email match first, then
    exact name. Returns None (not an error) on no match — a value with no
    internal-directory match (e.g. a vendor's own escalation_contact, an
    external email) is a legitimate, expected outcome, not a failure: not
    everyone an IdentityField points at is necessarily in this tenant's
    own employee directory.
    """
    system = CONNECTOR_TYPE_REGISTRY.get(_DIRECTORY_CONNECTOR_TYPE)
    entry = system["object_types"].get(_DIRECTORY_OBJECT_TYPE) if system else None
    if entry is None:
        return None

    connector = MockConnector.from_fixture_file(_REPO_ROOT / entry["fixture_path"], _DIRECTORY_OBJECT_TYPE)
    records = await connector.fetch_records(_DIRECTORY_OBJECT_TYPE)

    normalized = field_value.strip().lower()
    for record in records:
        if str(record.get("email", "")).lower() == normalized:
            return record
    for record in records:
        if str(record.get("name", "")).lower() == normalized:
            return record
    return None
