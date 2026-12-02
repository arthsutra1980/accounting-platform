"""stock core: items, item lines, immutable stock journal, Stock-in-Hand (plan 0012 BE1)

Three tenant tables (ADR-0030):

  * ``stock_items`` — the items master. Names stored NFC-normalised, unique per
    company on ``lower(name)``; ``UNIQUE (company_id, id)`` is the target of the
    composite FKs below so a row can never reference another company's item.
  * ``voucher_item_lines`` — the draft tier (mutable with its voucher, cascades
    with it). ``qty``/``value`` are always positive; a contra copy carries
    ``is_contra`` + ``offsets_item_line_id`` (the original line it undoes).
  * ``stock_entries`` — the posted tier: one **signed** row per posted item line,
    written by the posting engine in the same transaction as ``ledger_entries``.
    Immutable (BEFORE UPDATE OR DELETE trigger, like ``ledger_entries``);
    ``offsets_entry_id`` points an undo row at the row it undoes. Rows are never
    aggregated or compacted (FIFO-ready, plan 0012).

All three carry ``org_id`` + ``company_id`` with RLS ENABLE + FORCE + the tenant
policy (the app connects as table owner — conventions "trigger, not grants").

Seed backfill (idempotent): group ``Stock-in-Hand`` (asset, under Current
Assets) and the system ledger ``STOCK_IN_HAND`` for every company with a Current
Assets group. The ledger is named "Stock-in-Hand", or "Stock-in-Hand (items)"
when a ledger of that name already exists in the company.

Downgrade drops the tables and removes the seeded ledger/group only where
nothing references them. Run Alembic only with an explicit local DATABASE_URL.

Revision ID: e8b4d2f6a1c3
Revises: c7e3f1a9b2d4
Create Date: 2026-12-02 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e8b4d2f6a1c3'
down_revision: Union[str, None] = 'c7e3f1a9b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")

_NEW_TABLES = ("stock_items", "voucher_item_lines", "stock_entries")
_SEED_TABLES = ("account_groups", "ledgers")

# Idempotent (NOT EXISTS-guarded) seed backfill; a test runs it twice.
BACKFILL_SQL = ("""
        INSERT INTO account_groups (org_id, company_id, parent_id, name, nature,
                                    is_system)
        SELECT g.org_id, g.company_id, g.id, 'Stock-in-Hand', 'asset', true
        FROM account_groups g
        WHERE g.name = 'Current Assets'
          AND NOT EXISTS (SELECT 1 FROM account_groups x
                          WHERE x.company_id = g.company_id
                            AND x.name = 'Stock-in-Hand')
    """, """
        INSERT INTO ledgers (org_id, company_id, account_group_id, name, code,
                             is_system)
        SELECT g.org_id, g.company_id, g.id,
               CASE WHEN EXISTS (SELECT 1 FROM ledgers l
                                 WHERE l.company_id = g.company_id
                                   AND lower(l.name) = 'stock-in-hand')
                    THEN 'Stock-in-Hand (items)' ELSE 'Stock-in-Hand' END,
               'STOCK_IN_HAND', true
        FROM account_groups g
        WHERE g.name = 'Stock-in-Hand'
          AND NOT EXISTS (SELECT 1 FROM ledgers l
                          WHERE l.company_id = g.company_id
                            AND l.code = 'STOCK_IN_HAND')
          AND NOT EXISTS (SELECT 1 FROM ledgers l
                          WHERE l.company_id = g.company_id
                            AND lower(l.name) = 'stock-in-hand (items)')
    """)


def _tenant_cols():
    return [
        sa.Column('org_id', sa.UUID(), sa.ForeignKey(
            'organizations.id', ondelete='CASCADE',
            name=None), nullable=False, index=True),
        sa.Column('company_id', sa.UUID(), sa.ForeignKey(
            'companies.id', ondelete='CASCADE'), nullable=False, index=True),
    ]


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        f"FOR ALL USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})")


def upgrade() -> None:
    op.create_table(
        'stock_items',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        *_tenant_cols(),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('unit', sa.String(8), nullable=False,
                  server_default=sa.text("'NOS'")),
        sa.Column('hsn_sac', sa.String(8), nullable=True),
        sa.Column('gst_rate', sa.Numeric(9, 4), nullable=False),
        sa.Column('reorder_level', sa.Numeric(18, 3), nullable=True),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey(
            'users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_stock_items'),
        sa.UniqueConstraint('company_id', 'id',
                            name='uq_stock_items_company_id_id'),
        sa.CheckConstraint('gst_rate >= 0', name='ck_stock_items_gst_rate'),
        sa.CheckConstraint('reorder_level IS NULL OR reorder_level >= 0',
                           name='ck_stock_items_reorder_level'),
    )
    op.create_index('uq_stock_items_company_lower_name', 'stock_items',
                    ['company_id', sa.text('lower(name)')], unique=True)

    op.create_table(
        'voucher_item_lines',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        *_tenant_cols(),
        sa.Column('voucher_id', sa.UUID(), sa.ForeignKey(
            'vouchers.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('line_no', sa.Integer(), nullable=False),
        sa.Column('stock_item_id', sa.UUID(), nullable=False),
        sa.Column('qty', sa.Numeric(18, 3), nullable=False),
        sa.Column('unit', sa.String(8), nullable=False),
        sa.Column('rate', sa.Numeric(18, 4), nullable=False),
        sa.Column('value', sa.Numeric(18, 2), nullable=False),
        sa.Column('gst_rate', sa.Numeric(9, 4), nullable=True),
        sa.Column('is_contra', sa.Boolean(), nullable=False,
                  server_default=sa.text('false')),
        sa.Column('offsets_item_line_id', sa.UUID(), sa.ForeignKey(
            'voucher_item_lines.id', ondelete='RESTRICT'), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_voucher_item_lines'),
        sa.UniqueConstraint('voucher_id', 'line_no',
                            name='uq_voucher_item_lines_voucher_line_no'),
        sa.ForeignKeyConstraint(
            ['company_id', 'stock_item_id'],
            ['stock_items.company_id', 'stock_items.id'],
            name='fk_voucher_item_lines_company_item', ondelete='RESTRICT'),
        sa.CheckConstraint('qty > 0', name='ck_voucher_item_lines_qty'),
        sa.CheckConstraint('value >= 0', name='ck_voucher_item_lines_value'),
        sa.CheckConstraint('rate >= 0', name='ck_voucher_item_lines_rate'),
        sa.CheckConstraint('is_contra = (offsets_item_line_id IS NOT NULL)',
                           name='ck_voucher_item_lines_contra'),
    )
    op.create_index('ix_voucher_item_lines_company_item', 'voucher_item_lines',
                    ['company_id', 'stock_item_id'])

    op.create_table(
        'stock_entries',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        *_tenant_cols(),
        sa.Column('fy_id', sa.UUID(), sa.ForeignKey(
            'financial_years.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('voucher_id', sa.UUID(), sa.ForeignKey(
            'vouchers.id', ondelete='RESTRICT'), nullable=False, index=True),
        sa.Column('voucher_item_line_id', sa.UUID(), sa.ForeignKey(
            'voucher_item_lines.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('stock_item_id', sa.UUID(), nullable=False),
        sa.Column('entry_date', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('qty', sa.Numeric(18, 3), nullable=False),
        sa.Column('value', sa.Numeric(18, 2), nullable=False),
        sa.Column('offsets_entry_id', sa.UUID(), sa.ForeignKey(
            'stock_entries.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_stock_entries'),
        sa.UniqueConstraint('voucher_item_line_id',
                            name='uq_stock_entries_item_line'),
        sa.ForeignKeyConstraint(
            ['company_id', 'stock_item_id'],
            ['stock_items.company_id', 'stock_items.id'],
            name='fk_stock_entries_company_item', ondelete='RESTRICT'),
        sa.CheckConstraint("kind IN ('opening', 'purchase', 'sales')",
                           name='ck_stock_entries_kind'),
        # Sign rule: originals opening/purchase in (+), sales out (−); an undo
        # row (offsets_entry_id set) is the exact negation of the row it undoes
        # (checked by the posting engine — a CHECK cannot see the other row).
        sa.CheckConstraint(
            "qty <> 0 AND (offsets_entry_id IS NOT NULL "
            "OR (kind = 'sales') = (qty < 0))", name='ck_stock_entries_sign'),
        sa.CheckConstraint("value = 0 OR (value > 0) = (qty > 0)",
                           name='ck_stock_entries_value_sign'),
    )
    op.create_index('ix_stock_entries_company_fy_item_date', 'stock_entries',
                    ['company_id', 'fy_id', 'stock_item_id', 'entry_date'])
    op.create_index('uq_stock_entries_offsets', 'stock_entries',
                    ['offsets_entry_id'], unique=True,
                    postgresql_where=sa.text('offsets_entry_id IS NOT NULL'))

    for t in _NEW_TABLES:
        _rls(t)

    op.execute(
        "CREATE OR REPLACE FUNCTION stock_entries_immutable() "
        "RETURNS trigger AS $$ "
        "BEGIN "
        "  RAISE EXCEPTION 'stock_entries is append-only and immutable "
        "(ADR-0030); % is not allowed. Correct a posted voucher by posting a "
        "contra (cancel/reverse), never by mutating the stock journal.', "
        "TG_OP; "
        "END; "
        "$$ LANGUAGE plpgsql")
    op.execute(
        "CREATE TRIGGER trg_stock_entries_immutable "
        "BEFORE UPDATE OR DELETE ON stock_entries "
        "FOR EACH ROW EXECUTE FUNCTION stock_entries_immutable()")

    # --- seed backfill: Stock-in-Hand group + STOCK_IN_HAND ledger ---------
    for t in _SEED_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    for sql in BACKFILL_SQL:
        op.execute(sql)
    for t in _SEED_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_stock_entries_immutable ON stock_entries")
    op.execute("DROP FUNCTION IF EXISTS stock_entries_immutable()")
    op.drop_table('stock_entries')
    op.drop_table('voucher_item_lines')
    op.drop_table('stock_items')

    for t in ("account_groups", "ledgers", "voucher_lines", "ledger_entries"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        DELETE FROM ledgers l
        WHERE l.code = 'STOCK_IN_HAND' AND l.is_system
          AND NOT EXISTS (SELECT 1 FROM voucher_lines vl WHERE vl.ledger_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM ledger_entries le WHERE le.ledger_id = l.id)
    """)
    op.execute("""
        DELETE FROM account_groups g
        WHERE g.name = 'Stock-in-Hand' AND g.is_system
          AND NOT EXISTS (SELECT 1 FROM ledgers l WHERE l.account_group_id = g.id)
          AND NOT EXISTS (SELECT 1 FROM account_groups c WHERE c.parent_id = g.id)
    """)
    for t in ("account_groups", "ledgers", "voucher_lines", "ledger_entries"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
