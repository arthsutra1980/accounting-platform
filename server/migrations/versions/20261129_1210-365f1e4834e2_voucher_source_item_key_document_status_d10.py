"""voucher source_item_key + document status values (plan 0005, D1.0)

1. ``vouchers.source_item_key``: which invoice of the source document a draft
   came from (its position in ``extraction_json``). It joins the extraction
   idempotency key, so several same-direction invoices in one document no longer
   collapse into one draft. Set exactly when ``source='extraction'``.
2. ``documents.status``: widened from VARCHAR(16) (``partially_bridged`` is 17
   characters) and limited to the status machine's values.

**Data steps and RLS.** Both tables are under FORCE ROW LEVEL SECURITY and a
migration sets no tenant, so as the owning role an UPDATE would match **zero
rows without any error**. FORCE is lifted around each UPDATE (the owner then
bypasses RLS) and restored in the same transaction; the policies stay in place.

Downgrade refuses (the old unique key cannot be rebuilt) if some document
already has more than one voucher of a type: that data cannot be represented in
the old schema, and nothing is deleted to force it.

Revision ID: 365f1e4834e2
Revises: 6ea972c15b30
Create Date: 2026-11-29 12:10:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '365f1e4834e2'
down_revision: Union[str, None] = '6ea972c15b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STATUSES = ("'uploaded', 'extracted', 'reviewed', 'partially_bridged', "
             "'bridged', 'failed'")


def _update_all_tenants(table: str, statement: str) -> None:
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(statement)
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.add_column('vouchers',
                  sa.Column('source_item_key', sa.Integer(), nullable=True))
    # The old key allowed at most one extraction voucher per document + type, so
    # position 0 cannot collide.
    _update_all_tenants(
        'vouchers',
        "UPDATE vouchers SET source_item_key = 0 WHERE source = 'extraction'")
    op.create_check_constraint(
        op.f('ck_vouchers_source_item_key_matches_source'), 'vouchers',
        "(source = 'extraction') = (source_item_key IS NOT NULL)")
    op.create_check_constraint(
        op.f('ck_vouchers_source_item_key_nonneg'), 'vouchers',
        'source_item_key >= 0')
    op.drop_constraint('uq_vouchers_source_document', 'vouchers',
                       type_='unique')
    op.create_unique_constraint(
        'uq_vouchers_source_document', 'vouchers',
        ['company_id', 'source', 'source_document_id', 'source_item_key',
         'voucher_type_id'])

    op.alter_column('documents', 'status', type_=sa.String(length=32),
                    existing_type=sa.String(length=16), existing_nullable=False,
                    existing_server_default=sa.text("'uploaded'"))
    op.create_check_constraint(op.f('ck_documents_status_valid'), 'documents',
                               f'status IN ({_STATUSES})')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_documents_status_valid'), 'documents',
                       type_='check')
    _update_all_tenants(
        'documents',
        "UPDATE documents SET status = 'reviewed' "
        "WHERE status = 'partially_bridged'")
    op.alter_column('documents', 'status', type_=sa.String(length=16),
                    existing_type=sa.String(length=32), existing_nullable=False,
                    existing_server_default=sa.text("'uploaded'"))

    op.drop_constraint('uq_vouchers_source_document', 'vouchers',
                       type_='unique')
    op.create_unique_constraint(
        'uq_vouchers_source_document', 'vouchers',
        ['company_id', 'source', 'source_document_id', 'voucher_type_id'])
    op.drop_constraint(op.f('ck_vouchers_source_item_key_nonneg'), 'vouchers',
                       type_='check')
    op.drop_constraint(op.f('ck_vouchers_source_item_key_matches_source'),
                       'vouchers', type_='check')
    op.drop_column('vouchers', 'source_item_key')
