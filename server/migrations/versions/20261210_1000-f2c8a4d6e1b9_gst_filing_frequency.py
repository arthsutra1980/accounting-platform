"""companies.gst_filing_frequency: monthly | quarterly (plan 0018 C1)

A per-company setting (ADR-0038/0039, contract C-C1): how the GST page offers
return periods — calendar months, or QRMP quarters of the financial year.
``NOT NULL DEFAULT 'monthly'`` with a CHECK on the two values; every existing
company becomes ``monthly``. It changes only which periods are offered, never
any data. ``companies`` is not under RLS (org-scoped through memberships), so
no tenant context is needed.

Downgrade drops the CHECK and the column. Run Alembic only with an explicit
local DATABASE_URL.

Revision ID: f2c8a4d6e1b9
Revises: e9b3d5f7a2c4
Create Date: 2026-12-10 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'f2c8a4d6e1b9'
down_revision: Union[str, None] = 'e9b3d5f7a2c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('companies', sa.Column(
        'gst_filing_frequency', sa.String(16), nullable=False,
        server_default=sa.text("'monthly'")))
    op.create_check_constraint(
        op.f('ck_companies_gst_filing_frequency'), 'companies',
        "gst_filing_frequency IN ('monthly', 'quarterly')")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_companies_gst_filing_frequency'), 'companies',
                       type_='check')
    op.drop_column('companies', 'gst_filing_frequency')
