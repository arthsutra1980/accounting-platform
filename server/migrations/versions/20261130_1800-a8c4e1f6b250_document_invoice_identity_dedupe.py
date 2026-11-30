"""persistent duplicate detection: rejected_duplicate + invoice identity (plan 0008 BE1)

1. ``documents.status`` also allows ``rejected_duplicate``.
2. ``documents.party_gstin`` / ``invoice_number`` (nullable, not backfilled) and
   an index on (company_id, party_gstin, invoice_number) for the duplicate
   lookup.

Downgrade moves ``rejected_duplicate`` rows to ``failed``, which stays
unbridgeable. As in e5d2a9c14f73, FORCE ROW LEVEL SECURITY is lifted around that
UPDATE (otherwise it would silently match zero rows) and restored in the same
transaction.

Revision ID: a8c4e1f6b250
Revises: e5d2a9c14f73
Create Date: 2026-11-30 18:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a8c4e1f6b250'
down_revision: Union[str, None] = 'e5d2a9c14f73'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = ("'uploaded', 'queued', 'processing', 'extracted', 'reviewed', "
        "'partially_bridged', 'bridged', 'failed'")
_NEW = _OLD + ", 'rejected_duplicate'"
_INDEX = 'ix_documents_company_invoice_identity'


def _set_status_check(statuses: str) -> None:
    op.drop_constraint(op.f('ck_documents_status_valid'), 'documents',
                       type_='check')
    op.create_check_constraint(op.f('ck_documents_status_valid'), 'documents',
                               f'status IN ({statuses})')


def upgrade() -> None:
    op.add_column('documents', sa.Column('party_gstin', sa.String(64)))
    op.add_column('documents', sa.Column('invoice_number', sa.String(64)))
    op.create_index(_INDEX, 'documents',
                    ['company_id', 'party_gstin', 'invoice_number'])
    _set_status_check(_NEW)


def downgrade() -> None:
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE documents SET status = 'failed' "
               "WHERE status = 'rejected_duplicate'")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    _set_status_check(_OLD)
    op.drop_index(_INDEX, table_name='documents')
    op.drop_column('documents', 'invoice_number')
    op.drop_column('documents', 'party_gstin')
