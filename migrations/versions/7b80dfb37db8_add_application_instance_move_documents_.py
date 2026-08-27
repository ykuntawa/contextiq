"""add application_instance, move documents to reference it

Revision ID: 7b80dfb37db8
Revises: 99649247ae80
Create Date: 2026-08-14 13:20:50.310036

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7b80dfb37db8'
down_revision: Union[str, Sequence[str], None] = '99649247ae80'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('application_instances',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('state', sa.String(length=50), server_default='draft', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )

    # Add nullable first so pre-existing rows (from before instances existed)
    # can be backfilled instead of failing a NOT NULL constraint.
    op.add_column('application_documents', sa.Column('application_instance_id', sa.Integer(), nullable=True))

    # One ApplicationInstance per (tenant_id, application_id) that already has
    # a document — pre-instance documents were uploaded straight to the
    # Application, so they all land on one backfilled "legacy" instance.
    op.execute("""
        INSERT INTO application_instances (tenant_id, application_id, state, created_at, updated_at)
        SELECT DISTINCT tenant_id, application_id, 'draft', now(), now()
        FROM application_documents
    """)
    op.execute("""
        UPDATE application_documents ad
        SET application_instance_id = ai.id
        FROM application_instances ai
        WHERE ai.application_id = ad.application_id AND ai.tenant_id = ad.tenant_id
    """)

    op.alter_column('application_documents', 'application_instance_id', nullable=False)
    op.drop_constraint('application_documents_application_id_fkey', 'application_documents', type_='foreignkey')
    op.create_foreign_key(None, 'application_documents', 'application_instances', ['application_instance_id'], ['id'])
    op.drop_column('application_documents', 'application_id')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('application_documents', sa.Column('application_id', sa.INTEGER(), autoincrement=True, nullable=True))
    op.execute("""
        UPDATE application_documents ad
        SET application_id = ai.application_id
        FROM application_instances ai
        WHERE ai.id = ad.application_instance_id
    """)
    op.alter_column('application_documents', 'application_id', nullable=False)
    op.drop_constraint(None, 'application_documents', type_='foreignkey')
    op.create_foreign_key('application_documents_application_id_fkey', 'application_documents', 'applications', ['application_id'], ['id'])
    op.drop_column('application_documents', 'application_instance_id')
    op.drop_table('application_instances')
