"""per-company storage limits and platform settings (plan 0023 BE-B2, AC8)

* new ``platform_settings`` table — identity plane, no RLS, key → JSONB.
  Seeds ``storage`` with **no default limit** (the cap is not decided; a
  platform admin sets it in the panel) and a warning at 80 %.
* ``companies.storage_limit_mode`` ('default' | 'custom' | 'unlimited',
  default 'default') and ``storage_limit_bytes``, set only for 'custom'.

Downgrading drops the settings and every per-company limit.
Run Alembic only with an explicit local DATABASE_URL.

Revision ID: a7c3e9f1b5d2
Revises: f4b8d2a6c9e3
Create Date: 2026-12-17 14:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'a7c3e9f1b5d2'
down_revision: Union[str, None] = 'f4b8d2a6c9e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'platform_settings',
        sa.Column('key', sa.String(64), nullable=False),
        sa.Column('value', postgresql.JSONB(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('updated_by', sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ['updated_by'], ['users.id'], ondelete='SET NULL',
            name=op.f('fk_platform_settings_updated_by_users')),
        sa.PrimaryKeyConstraint('key', name=op.f('pk_platform_settings')))
    op.execute(
        "INSERT INTO platform_settings (key, value) VALUES "
        "('storage', '{\"default_limit_bytes\": null, \"warn_percent\": 80}')")

    op.add_column('companies', sa.Column(
        'storage_limit_mode', sa.String(16), nullable=False,
        server_default=sa.text("'default'")))
    op.add_column('companies', sa.Column(
        'storage_limit_bytes', sa.BigInteger(), nullable=True))
    op.create_check_constraint(
        op.f('ck_companies_storage_limit_mode'), 'companies',
        "storage_limit_mode IN ('default', 'custom', 'unlimited')")
    op.create_check_constraint(
        op.f('ck_companies_storage_limit_bytes'), 'companies',
        "(storage_limit_mode = 'custom') = (storage_limit_bytes IS NOT NULL)")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_companies_storage_limit_bytes'), 'companies',
                       type_='check')
    op.drop_constraint(op.f('ck_companies_storage_limit_mode'), 'companies',
                       type_='check')
    op.drop_column('companies', 'storage_limit_bytes')
    op.drop_column('companies', 'storage_limit_mode')
    op.drop_table('platform_settings')
