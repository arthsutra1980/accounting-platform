"""stock item mappings: description -> item / not-stock (plan 0012b BE1, ADR-0031)

One tenant table, ``stock_item_mappings``: how an invoice-line description
resolves to a stock item (``stock_item_id`` set) or is declared not stock
(``stock_item_id`` NULL). Company-wide (``party_id`` NULL) or for one party.

  * uniqueness: one company-wide row per ``(company_id, description_key)`` and
    one party row per ``(company_id, party_id, description_key)`` — two partial
    unique indexes (writes use ``INSERT … ON CONFLICT`` against them);
  * composite FKs ``(company_id, stock_item_id) -> stock_items`` (ON DELETE
    CASCADE: deleting an unused item removes its mappings) and
    ``(company_id, party_id) -> parties`` (ON DELETE CASCADE) so a row can
    never reference another company's item/party. ``parties`` had no
    ``UNIQUE (company_id, id)`` yet — added here as the FK target;
  * ``source_document_id -> documents ON DELETE SET NULL`` (advisory);
  * RLS ENABLE + FORCE + the tenant policy; a mutable master (no trigger).

Downgrade drops the table and the extra parties constraint. Run Alembic only
with an explicit local DATABASE_URL.

Revision ID: b7c4e9a2d6f1
Revises: e8b4d2f6a1c3
Create Date: 2026-12-02 12:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b7c4e9a2d6f1'
down_revision: Union[str, None] = 'e8b4d2f6a1c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")


def upgrade() -> None:
    op.create_unique_constraint('uq_parties_company_id_id', 'parties',
                                ['company_id', 'id'])
    op.create_table(
        'stock_item_mappings',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        sa.Column('org_id', sa.UUID(), sa.ForeignKey(
            'organizations.id', ondelete='CASCADE'), nullable=False,
            index=True),
        sa.Column('company_id', sa.UUID(), sa.ForeignKey(
            'companies.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('party_id', sa.UUID(), nullable=True),
        sa.Column('description_key', sa.Text(), nullable=False),
        sa.Column('stock_item_id', sa.UUID(), nullable=True),
        sa.Column('source_document_id', sa.UUID(), sa.ForeignKey(
            'documents.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey(
            'users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_by', sa.UUID(), sa.ForeignKey(
            'users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_stock_item_mappings'),
        sa.ForeignKeyConstraint(
            ['company_id', 'stock_item_id'],
            ['stock_items.company_id', 'stock_items.id'],
            name='fk_stock_item_mappings_company_item', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(
            ['company_id', 'party_id'],
            ['parties.company_id', 'parties.id'],
            name='fk_stock_item_mappings_company_party', ondelete='CASCADE'),
        sa.CheckConstraint(
            "description_key <> '' AND length(description_key) <= 120",
            name='ck_stock_item_mappings_key'),
    )
    op.create_index(
        'uq_stock_item_mappings_company_key', 'stock_item_mappings',
        ['company_id', 'description_key'], unique=True,
        postgresql_where=sa.text('party_id IS NULL'))
    op.create_index(
        'uq_stock_item_mappings_party_key', 'stock_item_mappings',
        ['company_id', 'party_id', 'description_key'], unique=True,
        postgresql_where=sa.text('party_id IS NOT NULL'))
    op.create_index('ix_stock_item_mappings_company_item', 'stock_item_mappings',
                    ['company_id', 'stock_item_id'])
    op.execute("ALTER TABLE stock_item_mappings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE stock_item_mappings FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY stock_item_mappings_tenant_isolation "
        "ON stock_item_mappings FOR ALL "
        f"USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})")


def downgrade() -> None:
    op.drop_table('stock_item_mappings')
    op.drop_constraint('uq_parties_company_id_id', 'parties', type_='unique')
