"""index documents by (company_id, content_sha256) (plan 0005, D1.3.1)

Backs the duplicate-upload lookup. Deliberately **not** unique: a failed upload
may be sent again, and rows saved before D1.3 may already hold the same bytes, so
uniqueness is enforced by a lock in the upload path. No data or RLS change.

Revision ID: b7d41c9a2e58
Revises: 365f1e4834e2
Create Date: 2026-11-29 14:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7d41c9a2e58'
down_revision: Union[str, None] = '365f1e4834e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_documents_company_content_sha256', 'documents',
                    ['company_id', 'content_sha256'])


def downgrade() -> None:
    op.drop_index('ix_documents_company_content_sha256',
                  table_name='documents')
