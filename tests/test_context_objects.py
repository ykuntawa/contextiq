"""
Unit tests for Context Object relationship traversal — specifically the
non-negotiable confirm-before-traverse rule (see CLAUDE.md). This is the
one rule that must never regress.
"""
from datetime import datetime

import pytest

from app.models import Relationship
from app.services.context_objects import UnconfirmedRelationshipError, traverse_relationship


async def test_traversal_refuses_when_unconfirmed():
    """No traversal without confirmed_at set — checked before any data access."""
    relationship = Relationship(
        tenant_id=3,
        context_object_id=1,
        related_object_name="Incident",
        join_condition="vendor_id = affected_ci.vendor_id",
        confirmed_at=None,
    )

    with pytest.raises(UnconfirmedRelationshipError):
        await traverse_relationship(session=None, relationship=relationship, source_record={})


async def test_traversal_returns_empty_when_source_field_missing():
    """source_field (parsed from join_condition) absent from source_record — nothing to match on, no data access."""
    relationship = Relationship(
        tenant_id=3,
        context_object_id=1,
        related_object_name="Incident",
        join_condition="vendor_id = affected_ci.vendor_id",
        confirmed_at=datetime.utcnow(),
    )

    result = await traverse_relationship(session=None, relationship=relationship, source_record={})

    assert result == []


async def test_traversal_refuses_even_with_high_ai_confidence():
    """
    An AI-suggested relationship with a high confidence score is still
    unconfirmed until a human confirms it — confidence never substitutes
    for confirmation, regardless of how high it is.
    """
    relationship = Relationship(
        tenant_id=3,
        context_object_id=1,
        related_object_name="Incident",
        join_condition="vendor_id = affected_ci.vendor_id",
        suggested_by="ai",
        confidence=0.99,
        confirmed_at=None,
    )

    with pytest.raises(UnconfirmedRelationshipError):
        await traverse_relationship(session=None, relationship=relationship, source_record={})
