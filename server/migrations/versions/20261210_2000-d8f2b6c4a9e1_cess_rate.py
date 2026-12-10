"""ad-valorem cess rate on stock items / groups and item lines (plan 0018 E3,
contract E-C1)

* ``stock_items.cess_rate`` / ``stock_groups.cess_rate`` numeric(9,4) NULL —
  ad-valorem %, 0 ≤ x ≤ 400 (CHECK); NULL = no cess. No runtime inheritance:
  like ``gst_rate`` the group's value is copied into a new item.
* ``voucher_item_lines.cess_rate`` numeric(9,4) NULL — the cess rate an item
  line was composed with, so a credit/debit note against the invoice uses the
  rate that invoice used for the item (E-C3, same rule as ``gst_rate``). NULL on
  older lines and on opening lines (= no cess).

No backfill: existing items have no cess and existing vouchers cess 0, which
is what they are. The cess system ledgers (E-C2) are created on first use.
Run Alembic only with an explicit local DATABASE_URL.

Revision ID: d8f2b6c4a9e1
Revises: c3e7a1f9d2b4
Create Date: 2026-12-10 20:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd8f2b6c4a9e1'
down_revision: Union[str, None] = 'c3e7a1f9d2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHECK = "cess_rate IS NULL OR (cess_rate >= 0 AND cess_rate <= 400)"


def upgrade() -> None:
    for table in ('stock_items', 'stock_groups'):
        op.add_column(table, sa.Column('cess_rate', sa.Numeric(9, 4),
                                       nullable=True))
        op.create_check_constraint(op.f(f'ck_{table}_cess_rate'), table,
                                   _CHECK)
    op.add_column('voucher_item_lines', sa.Column(
        'cess_rate', sa.Numeric(9, 4), nullable=True))


def downgrade() -> None:
    op.drop_column('voucher_item_lines', 'cess_rate')
    for table in ('stock_groups', 'stock_items'):
        op.drop_constraint(op.f(f'ck_{table}_cess_rate'), table,
                           type_='check')
        op.drop_column(table, 'cess_rate')
