"""one reversal voucher per original (plan 0005, D3.0.1)

Partial unique index on ``vouchers.reverses_voucher_id``: the database itself
refuses a second reversal of one voucher. The upgrade fails if such a pair
already exists; those books need a manual correction first. No data or RLS
change.

Revision ID: c3a1f5d80b27
Revises: b7d41c9a2e58
Create Date: 2026-11-29 15:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c3a1f5d80b27'
down_revision: Union[str, None] = 'b7d41c9a2e58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        'uq_vouchers_reverses_voucher_id', 'vouchers', ['reverses_voucher_id'],
        unique=True,
        postgresql_where=sa.text('reverses_voucher_id IS NOT NULL'))


def downgrade() -> None:
    op.drop_index('uq_vouchers_reverses_voucher_id', table_name='vouchers')
