"""voucher GST identity + voucher_gst_lines (plan 0018 A1, ADR-0039)

Schema only (the A5 migration backfills data).

``vouchers`` gains six nullable columns so non-GST vouchers stay valid:
``party_invoice_no`` / ``party_invoice_date`` (purchase: the supplier's invoice),
``external_invoice_no`` (sales: optional number from another billing system),
``place_of_supply`` (state code), ``party_gstin`` (snapshot of the counter-party
GSTIN at save) and ``gst_detail_status`` (``complete`` | ``incomplete``). Index
``(company_id, party_gstin, party_invoice_no)`` serves the duplicate guard.

New tenant table ``voucher_gst_lines`` — one row per (voucher, rate, HSN) with
taxable value, IGST/CGST/SGST/cess, qty + UQC. Carries its own ``org_id`` +
``company_id``; RLS ENABLE + FORCE + the tenant policy. CHECK
``igst = 0 OR (cgst = 0 AND sgst = 0)``. A ``BEFORE UPDATE OR DELETE`` trigger
refuses to change a row whose voucher is no longer a ``draft`` (posted vouchers'
GST detail is never updated — corrections go through cancel/reverse); a parent
already deleted by an FK cascade is not blocked. INSERT is unaffected.

Downgrade drops the table, trigger and the voucher columns. Run Alembic only
with an explicit local DATABASE_URL.

Revision ID: c5e2a8d9f4b1
Revises: a4c9e1f7b3d5
Create Date: 2026-12-09 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c5e2a8d9f4b1'
down_revision: Union[str, None] = 'a4c9e1f7b3d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")


def upgrade() -> None:
    op.add_column('vouchers', sa.Column('party_invoice_no', sa.String(32),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('party_invoice_date', sa.Date(),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('external_invoice_no', sa.String(32),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('place_of_supply', sa.String(2),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('party_gstin', sa.String(15),
                                        nullable=True))
    op.add_column('vouchers', sa.Column('gst_detail_status', sa.String(12),
                                        nullable=True))
    op.create_check_constraint(
        'ck_vouchers_gst_detail_status', 'vouchers',
        "gst_detail_status IS NULL OR gst_detail_status IN "
        "('complete', 'incomplete')")
    op.create_index('ix_vouchers_company_party_gstin_invoice', 'vouchers',
                    ['company_id', 'party_gstin', 'party_invoice_no'])

    op.create_table(
        'voucher_gst_lines',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'),
                  nullable=False),
        sa.Column('org_id', sa.UUID(), sa.ForeignKey(
            'organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('company_id', sa.UUID(), sa.ForeignKey(
            'companies.id', ondelete='CASCADE'), nullable=False),
        sa.Column('voucher_id', sa.UUID(), sa.ForeignKey(
            'vouchers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('line_no', sa.Integer(), nullable=False),
        sa.Column('hsn_sac', sa.String(8), nullable=True),
        sa.Column('gst_rate', sa.Numeric(9, 4), nullable=False),
        sa.Column('taxable_value', sa.Numeric(18, 2), nullable=False),
        sa.Column('igst', sa.Numeric(18, 2), server_default=sa.text('0'),
                  nullable=False),
        sa.Column('cgst', sa.Numeric(18, 2), server_default=sa.text('0'),
                  nullable=False),
        sa.Column('sgst', sa.Numeric(18, 2), server_default=sa.text('0'),
                  nullable=False),
        sa.Column('cess', sa.Numeric(18, 2), server_default=sa.text('0'),
                  nullable=False),
        sa.Column('qty', sa.Numeric(18, 3), nullable=True),
        sa.Column('uqc', sa.String(8), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_voucher_gst_lines'),
        sa.UniqueConstraint('voucher_id', 'line_no',
                            name='uq_voucher_gst_lines_voucher_line_no'),
        sa.CheckConstraint('igst = 0 OR (cgst = 0 AND sgst = 0)',
                           name='ck_voucher_gst_lines_igst_xor_cgst_sgst'),
    )
    op.create_index('ix_voucher_gst_lines_org_id', 'voucher_gst_lines',
                    ['org_id'])
    op.create_index('ix_voucher_gst_lines_company_id', 'voucher_gst_lines',
                    ['company_id'])
    op.create_index('ix_voucher_gst_lines_voucher_id', 'voucher_gst_lines',
                    ['voucher_id'])
    op.create_index('ix_voucher_gst_lines_company_voucher', 'voucher_gst_lines',
                    ['company_id', 'voucher_id'])
    op.execute("ALTER TABLE voucher_gst_lines ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE voucher_gst_lines FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY voucher_gst_lines_tenant_isolation "
        "ON voucher_gst_lines FOR ALL "
        f"USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})")
    op.execute(
        "CREATE OR REPLACE FUNCTION voucher_gst_lines_frozen() "
        "RETURNS trigger AS $$ "
        "BEGIN "
        "  IF EXISTS (SELECT 1 FROM vouchers v WHERE v.id = OLD.voucher_id "
        "             AND v.status <> 'draft') THEN "
        "    RAISE EXCEPTION 'voucher_gst_lines of a posted voucher are "
        "immutable (ADR-0039); % is not allowed. Correct a posted voucher by "
        "cancel/reverse (or a credit/debit note).', TG_OP; "
        "  END IF; "
        "  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; "
        "  RETURN NEW; "
        "END; "
        "$$ LANGUAGE plpgsql")
    op.execute(
        "CREATE TRIGGER trg_voucher_gst_lines_frozen "
        "BEFORE UPDATE OR DELETE ON voucher_gst_lines "
        "FOR EACH ROW EXECUTE FUNCTION voucher_gst_lines_frozen()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_voucher_gst_lines_frozen "
               "ON voucher_gst_lines")
    op.execute("DROP FUNCTION IF EXISTS voucher_gst_lines_frozen()")
    op.drop_table('voucher_gst_lines')
    op.drop_index('ix_vouchers_company_party_gstin_invoice',
                  table_name='vouchers')
    op.drop_constraint('ck_vouchers_gst_detail_status', 'vouchers',
                       type_='check')
    for col in ('gst_detail_status', 'party_gstin', 'place_of_supply',
                'external_invoice_no', 'party_invoice_date',
                'party_invoice_no'):
        op.drop_column('vouchers', col)
