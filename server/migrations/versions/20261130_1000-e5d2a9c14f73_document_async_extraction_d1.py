"""async extraction: queued/processing statuses + attempt counter (plan 0007 D)

1. ``documents.status`` also allows ``queued`` and ``processing``.
2. ``documents.extraction_attempts``: how many times an extraction job has
   claimed the document, so the retry budget survives worker crashes.

Downgrade moves ``queued`` / ``processing`` rows to ``uploaded``. The table is
under FORCE ROW LEVEL SECURITY and a migration sets no tenant, so FORCE is
lifted around that UPDATE (otherwise it would silently match zero rows) and
restored in the same transaction.

Revision ID: e5d2a9c14f73
Revises: c3a1f5d80b27
Create Date: 2026-11-30 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e5d2a9c14f73'
down_revision: Union[str, None] = 'c3a1f5d80b27'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = ("'uploaded', 'extracted', 'reviewed', 'partially_bridged', "
        "'bridged', 'failed'")
_NEW = _OLD + ", 'queued', 'processing'"


def _set_status_check(statuses: str) -> None:
    op.drop_constraint(op.f('ck_documents_status_valid'), 'documents',
                       type_='check')
    op.create_check_constraint(op.f('ck_documents_status_valid'), 'documents',
                               f'status IN ({statuses})')


def upgrade() -> None:
    op.add_column('documents', sa.Column(
        'extraction_attempts', sa.Integer(), nullable=False,
        server_default=sa.text('0')))
    _set_status_check(_NEW)


def downgrade() -> None:
    op.execute("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE documents SET status = 'uploaded' "
               "WHERE status IN ('queued', 'processing')")
    op.execute("ALTER TABLE documents FORCE ROW LEVEL SECURITY")
    _set_status_check(_OLD)
    op.drop_column('documents', 'extraction_attempts')
