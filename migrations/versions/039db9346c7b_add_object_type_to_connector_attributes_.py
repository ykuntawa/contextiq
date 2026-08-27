"""add object_type to connector_attributes and source_object_type to context_objects

Revision ID: 039db9346c7b
Revises: b3deaed96cb2
Create Date: 2026-08-18 21:03:08.155231

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '039db9346c7b'
down_revision: Union[str, Sequence[str], None] = 'b3deaed96cb2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Schema change + data backfill together (pre-v1 migration convention —
    see CLAUDE.md): Connector.type stops meaning "one system + one
    endpoint conflated" (e.g. "salesforce_case") and goes back to meaning
    just the system ("salesforce"); which endpoint/object type a Context
    Object or ConnectorAttribute selection is about is now explicit.
    """
    op.add_column('connector_attributes', sa.Column('object_type', sa.String(length=100), nullable=True))
    op.add_column('context_objects', sa.Column('source_object_type', sa.String(length=100), nullable=True))

    # The only conflated type in current data: "salesforce_case" was really
    # "salesforce" (the system) + "case" (the object type).
    op.execute("UPDATE connectors SET type = 'salesforce' WHERE type = 'salesforce_case'")

    op.execute(
        "UPDATE connector_attributes SET object_type = 'incident' "
        "WHERE connector_id IN (SELECT id FROM connectors WHERE type = 'servicenow')"
    )
    op.execute(
        "UPDATE connector_attributes SET object_type = 'purchaseorder' "
        "WHERE connector_id IN (SELECT id FROM connectors WHERE type = 'netsuite')"
    )
    op.execute(
        "UPDATE connector_attributes SET object_type = 'case' "
        "WHERE connector_id IN (SELECT id FROM connectors WHERE type = 'salesforce')"
    )

    op.execute(
        "UPDATE context_objects SET source_object_type = 'incident' "
        "WHERE source_type = 'connector' AND source_id IN (SELECT id FROM connectors WHERE type = 'servicenow')"
    )
    op.execute(
        "UPDATE context_objects SET source_object_type = 'purchaseorder' "
        "WHERE source_type = 'connector' AND source_id IN (SELECT id FROM connectors WHERE type = 'netsuite')"
    )
    op.execute(
        "UPDATE context_objects SET source_object_type = 'case' "
        "WHERE source_type = 'connector' AND source_id IN (SELECT id FROM connectors WHERE type = 'salesforce')"
    )

    op.alter_column('connector_attributes', 'object_type', existing_type=sa.String(length=100), nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('context_objects', 'source_object_type')
    op.drop_column('connector_attributes', 'object_type')
    op.execute("UPDATE connectors SET type = 'salesforce_case' WHERE type = 'salesforce'")
