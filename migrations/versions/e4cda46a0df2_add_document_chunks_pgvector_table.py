"""add document_chunks pgvector table

Revision ID: e4cda46a0df2
Revises: 506156ce224f
Create Date: 2026-08-21 13:25:59.826247

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = 'e4cda46a0df2'
down_revision: Union[str, Sequence[str], None] = '506156ce224f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table('document_chunks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('application_document_id', sa.Integer(), nullable=False),
    sa.Column('chunk_index', sa.Integer(), nullable=False),
    sa.Column('text', sa.String(), nullable=False),
    sa.Column('embedding', Vector(768), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_document_id'], ['application_documents.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_document_chunks_tenant_document', 'document_chunks', ['tenant_id', 'application_document_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_document_chunks_tenant_document', table_name='document_chunks')
    op.drop_table('document_chunks')
    # Deliberately not dropping the `vector` extension — other objects could
    # come to depend on it; that's a separate, explicit decision, not an
    # automatic side effect of removing one table.
