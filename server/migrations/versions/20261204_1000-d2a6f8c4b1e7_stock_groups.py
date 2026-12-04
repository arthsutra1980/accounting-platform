"""stock groups: a tree of item groups with default HSN / GST rate (plan 0015 B2,
ADR-0035)

  * ``stock_groups`` — tenant table. ``name`` stored NFC-normalised, unique per
    company on ``lower(name)``; ``UNIQUE (company_id, id)`` is the target of the
    composite FKs, so a parent or an item can never point into another company.
    ``hsn_sac`` / ``gst_rate`` are defaults copied into new items (D-B1);
  * ``stock_items.group_id`` — nullable, composite FK ON DELETE RESTRICT;
  * RLS ENABLE + FORCE + the tenant policy, as ``stock_items``.

Downgrade drops the column and the table. Run Alembic only with an explicit
local DATABASE_URL.

Revision ID: d2a6f8c4b1e7
Revises: b7c4e9a2d6f1
Create Date: 2026-12-04 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd2a6f8c4b1e7'
down_revision: Union[str, None] = 'b7c4e9a2d6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")


def upgrade() -> None:
    op.create_table(
        'stock_groups',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        sa.Column('org_id', sa.UUID(), sa.ForeignKey(
            'organizations.id', ondelete='CASCADE'), nullable=False,
            index=True),
        sa.Column('company_id', sa.UUID(), sa.ForeignKey(
            'companies.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('parent_id', sa.UUID(), nullable=True),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('hsn_sac', sa.String(8), nullable=True),
        sa.Column('gst_rate', sa.Numeric(9, 4), nullable=True),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey(
            'users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_stock_groups'),
        sa.UniqueConstraint('company_id', 'id',
                            name='uq_stock_groups_company_id_id'),
        sa.ForeignKeyConstraint(
            ['company_id', 'parent_id'],
            ['stock_groups.company_id', 'stock_groups.id'],
            name='fk_stock_groups_company_parent', ondelete='RESTRICT'),
        sa.CheckConstraint('gst_rate >= 0', name='ck_stock_groups_gst_rate'),
    )
    op.create_index('uq_stock_groups_company_lower_name', 'stock_groups',
                    ['company_id', sa.text('lower(name)')], unique=True)
    op.create_index('ix_stock_groups_company_parent', 'stock_groups',
                    ['company_id', 'parent_id'])

    op.execute("ALTER TABLE stock_groups ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE stock_groups FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY stock_groups_tenant_isolation ON stock_groups "
        f"FOR ALL USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})")

    op.add_column('stock_items', sa.Column('group_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'fk_stock_items_company_group', 'stock_items', 'stock_groups',
        ['company_id', 'group_id'], ['company_id', 'id'], ondelete='RESTRICT')
    op.create_index('ix_stock_items_company_group', 'stock_items',
                    ['company_id', 'group_id'])


def downgrade() -> None:
    op.drop_index('ix_stock_items_company_group', table_name='stock_items')
    op.drop_constraint('fk_stock_items_company_group', 'stock_items',
                       type_='foreignkey')
    op.drop_column('stock_items', 'group_id')
    op.drop_table('stock_groups')
