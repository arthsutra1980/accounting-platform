"""document original columns (plan 0005, D0.3)

Integrity facts about the retained original of a document (ADR-0022):
``content_sha256``, ``byte_size`` and ``content_type`` (sniffed from the bytes).
All nullable, so rows that predate byte retention survive. Same table, so its
Row-Level Security policy applies unchanged.

Revision ID: 6ea972c15b30
Revises: f097c32ae5b1
Create Date: 2026-11-29 12:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '6ea972c15b30'
down_revision: Union[str, None] = 'f097c32ae5b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('documents',
                  sa.Column('content_sha256', sa.CHAR(length=64), nullable=True))
    op.add_column('documents',
                  sa.Column('byte_size', sa.BigInteger(), nullable=True))
    op.add_column('documents',
                  sa.Column('content_type', sa.String(length=128), nullable=True))
    op.create_check_constraint(op.f('ck_documents_byte_size_nonneg'),
                               'documents', 'byte_size >= 0')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_documents_byte_size_nonneg'), 'documents',
                       type_='check')
    op.drop_column('documents', 'content_type')
    op.drop_column('documents', 'byte_size')
    op.drop_column('documents', 'content_sha256')
