"""add duplicate detection fields

Revision ID: aa0865402514
Revises: e4cda46a0df2
Create Date: 2026-08-24 12:32:39.862746

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aa0865402514'
down_revision: Union[str, Sequence[str], None] = 'e4cda46a0df2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Note: autogenerate also proposed dropping/recreating
    # ix_document_chunks_tenant_document — a spurious diff unrelated to this
    # feature (a Vector-column index-reflection quirk), removed by hand.
    op.add_column('field_definitions', sa.Column('is_duplicate_match_field', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('insights', sa.Column('insight_type', sa.String(length=20), server_default='comparison', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('insights', 'insight_type')
    op.drop_column('field_definitions', 'is_duplicate_match_field')
