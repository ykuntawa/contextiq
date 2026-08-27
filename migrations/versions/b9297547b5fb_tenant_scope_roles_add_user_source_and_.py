"""tenant-scope roles, add user source and email uniqueness

Revision ID: b9297547b5fb
Revises: 22ad02b488dd
Create Date: 2026-08-16 11:11:02.504874

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b9297547b5fb'
down_revision: Union[str, Sequence[str], None] = '22ad02b488dd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Role was previously a global catalog (4 rows: AP Manager, CFO, Legal,
    # Admin) shared across every tenant — now tenant-scoped (see Role
    # docstring in app/models.py). Nullable-first-then-backfill-then-tighten,
    # same pattern used for application_documents.application_instance_id:
    # add nullable, expand each tenant-less template row into one row per
    # existing tenant, drop the templates, then tighten to NOT NULL + FK +
    # a per-tenant unique constraint.
    op.add_column('roles', sa.Column('tenant_id', sa.Integer(), nullable=True))
    # Old global unique(name) must go before backfill inserts duplicate
    # names across tenants (e.g. "AP Manager" once per tenant).
    op.drop_constraint('roles_name_key', 'roles', type_='unique')

    op.execute(
        """
        INSERT INTO roles (tenant_id, name, description, created_at)
        SELECT t.id, r.name, r.description, now()
        FROM tenants t
        CROSS JOIN (SELECT name, description FROM roles WHERE tenant_id IS NULL) r
        """
    )
    op.execute("DELETE FROM roles WHERE tenant_id IS NULL")

    op.alter_column('roles', 'tenant_id', nullable=False)
    op.create_unique_constraint('uq_roles_tenant_id_name', 'roles', ['tenant_id', 'name'])
    op.create_foreign_key('fk_roles_tenant_id_tenants', 'roles', 'tenants', ['tenant_id'], ['id'])

    op.add_column('users', sa.Column('source', sa.String(length=50), server_default='manual', nullable=False))
    op.create_unique_constraint('uq_users_tenant_id_email', 'users', ['tenant_id', 'email'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_users_tenant_id_email', 'users', type_='unique')
    op.drop_column('users', 'source')

    op.drop_constraint('fk_roles_tenant_id_tenants', 'roles', type_='foreignkey')
    op.drop_constraint('uq_roles_tenant_id_name', 'roles', type_='unique')
    # Best-effort collapse back to one global row per distinct role name —
    # not data-preserving (per-tenant descriptions/timestamps are lost),
    # since "global catalog" can't be perfectly reconstructed from
    # per-tenant rows that may have since diverged.
    op.execute("DELETE FROM roles a USING roles b WHERE a.id > b.id AND a.name = b.name")
    op.create_unique_constraint('roles_name_key', 'roles', ['name'])
    op.drop_column('roles', 'tenant_id')
