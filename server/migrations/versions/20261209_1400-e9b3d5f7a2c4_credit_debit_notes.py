"""credit / debit notes: voucher columns, stock return kinds, seeded types (plan 0018 B1)

Schema + seed for the GST credit note / debit note voucher types (ADR-0039):

* ``vouchers`` gains four nullable columns — ``against_voucher_id`` (self FK,
  RESTRICT; the invoice a note is against), ``original_invoice_no`` /
  ``original_invoice_date`` (the original's invoice no./date, taken from it when
  linked, typed otherwise) and ``note_reason`` (``return | price_change |
  other``, CHECK) — plus a partial index on ``against_voucher_id``.
* ``stock_entries`` kind CHECK gains ``sales_return`` (qty +) and
  ``purchase_return`` (qty −); the sign CHECK is widened to match (an outward
  kind is ``sales`` or ``purchase_return``). Existing rows all satisfy both.
* Every existing company gets the two voucher types ``CREDIT_NOTE`` (prefix
  ``CN``) and ``DEBIT_NOTE`` (``DN``), natures ``credit_note`` / ``debit_note``.
  Idempotent (skips a company that already has the code, or a type with the
  same name). New companies get them from ``coa.DEFAULT_VOUCHER_TYPES``.

**RLS.** ``voucher_types`` is under FORCE ROW LEVEL SECURITY and a migration
sets no tenant, so FORCE is lifted around the data step and restored in the
same transaction (same as ``d7f3b6a1c8e2``).

Downgrade removes the two types from companies that have no voucher of them
(a type in use is kept; the schema step then fails loudly on the CHECK/rows if
return rows exist), restores the CHECKs and drops the columns. Run Alembic only
with an explicit local DATABASE_URL.

Revision ID: e9b3d5f7a2c4
Revises: d7f3b6a1c8e2
Create Date: 2026-12-09 14:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e9b3d5f7a2c4'
down_revision: Union[str, None] = 'd7f3b6a1c8e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (code, name, nature, prefix)
_TYPES = (("CREDIT_NOTE", "Credit Note", "credit_note", "CN"),
          ("DEBIT_NOTE", "Debit Note", "debit_note", "DN"))


def upgrade() -> None:
    op.add_column('vouchers', sa.Column('against_voucher_id', sa.UUID(),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('original_invoice_no', sa.String(32),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('original_invoice_date', sa.Date(),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('note_reason', sa.String(16),
                                        nullable=True))
    op.create_foreign_key(
        'fk_vouchers_against_voucher_id_vouchers', 'vouchers', 'vouchers',
        ['against_voucher_id'], ['id'], ondelete='RESTRICT')
    op.create_check_constraint(
        op.f('ck_vouchers_note_reason'), 'vouchers',
        "note_reason IS NULL OR note_reason IN "
        "('return', 'price_change', 'other')")
    op.create_index('ix_vouchers_against_voucher_id', 'vouchers',
                    ['against_voucher_id'],
                    postgresql_where=sa.text('against_voucher_id IS NOT NULL'))

    op.drop_constraint('ck_stock_entries_kind', 'stock_entries', type_='check')
    op.drop_constraint('ck_stock_entries_sign', 'stock_entries', type_='check')
    # (the naming convention prefixes a plain name, so the older constraints are
    # stored as ``ck_stock_entries_ck_stock_entries_kind``; the new ones use the
    # final name via ``op.f``)
    op.create_check_constraint(
        op.f('ck_stock_entries_kind'), 'stock_entries',
        "kind IN ('opening', 'purchase', 'sales', 'sales_return', "
        "'purchase_return')")
    op.create_check_constraint(
        op.f('ck_stock_entries_sign'), 'stock_entries',
        "qty <> 0 AND (offsets_entry_id IS NOT NULL "
        "OR (kind IN ('sales', 'purchase_return')) = (qty < 0))")

    # --- seed the two voucher types for every existing company -------------
    op.execute("ALTER TABLE voucher_types NO FORCE ROW LEVEL SECURITY")
    try:
        for code, name, nature, prefix in _TYPES:
            op.execute(sa.text(
                "INSERT INTO voucher_types (org_id, company_id, name, code, "
                "nature, number_prefix, number_width, is_system) "
                "SELECT c.org_id, c.id, :name, :code, :nature, :prefix, 4, "
                "true FROM companies c WHERE NOT EXISTS ("
                "SELECT 1 FROM voucher_types vt WHERE vt.company_id = c.id "
                "AND (vt.code = :code OR lower(vt.name) = lower(:name)))"
            ).bindparams(name=name, code=code, nature=nature, prefix=prefix))
    finally:
        op.execute("ALTER TABLE voucher_types FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE voucher_types NO FORCE ROW LEVEL SECURITY")
    try:
        op.execute(
            "DELETE FROM voucher_types vt WHERE vt.code IN "
            "('CREDIT_NOTE', 'DEBIT_NOTE') AND NOT EXISTS ("
            "SELECT 1 FROM vouchers v WHERE v.voucher_type_id = vt.id)")
    finally:
        op.execute("ALTER TABLE voucher_types FORCE ROW LEVEL SECURITY")

    op.drop_constraint(op.f('ck_stock_entries_sign'), 'stock_entries',
                       type_='check')
    op.drop_constraint(op.f('ck_stock_entries_kind'), 'stock_entries',
                       type_='check')
    op.create_check_constraint(
        'ck_stock_entries_kind', 'stock_entries',
        "kind IN ('opening', 'purchase', 'sales')")
    op.create_check_constraint(
        'ck_stock_entries_sign', 'stock_entries',
        "qty <> 0 AND (offsets_entry_id IS NOT NULL "
        "OR (kind = 'sales') = (qty < 0))")

    op.drop_index('ix_vouchers_against_voucher_id', table_name='vouchers')
    op.drop_constraint(op.f('ck_vouchers_note_reason'), 'vouchers',
                       type_='check')
    op.drop_constraint('fk_vouchers_against_voucher_id_vouchers', 'vouchers',
                       type_='foreignkey')
    op.drop_column('vouchers', 'note_reason')
    op.drop_column('vouchers', 'original_invoice_date')
    op.drop_column('vouchers', 'original_invoice_no')
    op.drop_column('vouchers', 'against_voucher_id')
