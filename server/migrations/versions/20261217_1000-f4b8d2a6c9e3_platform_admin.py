"""platform admin and suspension (plan 0023 BE-A1, ADR-0046)

* ``users.is_platform_admin`` boolean NOT NULL DEFAULT false.
* ``users`` / ``organizations``: ``suspended_at``, ``suspended_by`` (FK users,
  SET NULL), ``suspension_reason``. ``users.status`` is a plain string, so the
  new value ``suspended`` needs no DDL.
* ``organizations.status`` varchar(16) NOT NULL DEFAULT 'active', CHECK in
  ('active', 'suspended').
* new ``platform_audit_logs`` table — identity plane, no RLS, append-only by
  way of its repository.

Downgrading drops the audit log and every suspension. A user left
``suspended`` is set to ``disabled``, which the older code refuses.
Run Alembic only with an explicit local DATABASE_URL.

Revision ID: f4b8d2a6c9e3
Revises: e5a9c3d7b1f2
Create Date: 2026-12-17 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f4b8d2a6c9e3'
down_revision: Union[str, None] = 'e5a9c3d7b1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_suspension(table: str) -> None:
    op.add_column(table, sa.Column('suspended_at', sa.DateTime(timezone=True),
                                   nullable=True))
    op.add_column(table, sa.Column('suspended_by', sa.UUID(), nullable=True))
    op.add_column(table, sa.Column('suspension_reason', sa.Text(),
                                   nullable=True))
    op.create_foreign_key(
        op.f(f'fk_{table}_suspended_by_users'), table, 'users',
        ['suspended_by'], ['id'], ondelete='SET NULL')


def _drop_suspension(table: str) -> None:
    op.drop_constraint(op.f(f'fk_{table}_suspended_by_users'), table,
                       type_='foreignkey')
    op.drop_column(table, 'suspension_reason')
    op.drop_column(table, 'suspended_by')
    op.drop_column(table, 'suspended_at')


def upgrade() -> None:
    op.add_column('users', sa.Column(
        'is_platform_admin', sa.Boolean(), nullable=False,
        server_default=sa.text('false')))
    _add_suspension('users')
    op.add_column('organizations', sa.Column(
        'status', sa.String(16), nullable=False,
        server_default=sa.text("'active'")))
    op.create_check_constraint(
        op.f('ck_organizations_status'), 'organizations',
        "status IN ('active', 'suspended')")
    _add_suspension('organizations')

    op.create_table(
        'platform_audit_logs',
        sa.Column('id', sa.UUID(), nullable=False,
                  server_default=sa.text('gen_random_uuid()')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('actor_user_id', sa.UUID(), nullable=True),
        sa.Column('actor_label', sa.String(64), nullable=False),
        sa.Column('action', sa.String(48), nullable=False),
        sa.Column('target_type', sa.String(16), nullable=False),
        sa.Column('target_id', sa.UUID(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('before_json', postgresql.JSONB(), nullable=True),
        sa.Column('after_json', postgresql.JSONB(), nullable=True),
        sa.ForeignKeyConstraint(
            ['actor_user_id'], ['users.id'], ondelete='SET NULL',
            name=op.f('fk_platform_audit_logs_actor_user_id_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_audit_logs')))
    op.create_index(
        'ix_platform_audit_logs_target', 'platform_audit_logs',
        ['target_type', 'target_id', sa.text('created_at DESC')])
    op.create_index(
        'ix_platform_audit_logs_created_at', 'platform_audit_logs',
        [sa.text('created_at DESC')])


def downgrade() -> None:
    op.drop_table('platform_audit_logs')
    _drop_suspension('organizations')
    op.drop_constraint(op.f('ck_organizations_status'), 'organizations',
                       type_='check')
    op.drop_column('organizations', 'status')
    op.execute("UPDATE users SET status = 'disabled' "
               "WHERE status = 'suspended'")
    _drop_suspension('users')
    op.drop_column('users', 'is_platform_admin')
