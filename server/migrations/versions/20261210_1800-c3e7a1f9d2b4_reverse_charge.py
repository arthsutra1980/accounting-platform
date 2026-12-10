"""reverse charge: voucher flag + supplier default (plan 0018 E1, contract E-C1)

* ``vouchers.reverse_charge`` bool NOT NULL default false — a purchase (or its
  debit note) whose tax the recipient pays under reverse charge. Existing rows
  are not RCM, so the default is the truth: no backfill.
* ``parties.reverse_charge_default`` bool NOT NULL default false — "purchases
  from this supplier are usually under reverse charge" (pre-ticks the flag).

The flag is part of the posted-voucher freeze: a ``BEFORE UPDATE OF
reverse_charge`` trigger refuses to change it once the voucher is no longer a
draft (posted vouchers are immutable; the app connects as the table owner, so
grants would not bind it).

The RCM system ledgers (E-C2) are created on first use, not seeded, so this
migration writes no ledgers. Downgrade drops the trigger, function and columns.
Run Alembic only with an explicit local DATABASE_URL.

Revision ID: c3e7a1f9d2b4
Revises: b7d4e2a9c6f1
Create Date: 2026-12-10 18:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c3e7a1f9d2b4'
down_revision: Union[str, None] = 'b7d4e2a9c6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('vouchers', sa.Column(
        'reverse_charge', sa.Boolean(), server_default=sa.text('false'),
        nullable=False))
    op.add_column('parties', sa.Column(
        'reverse_charge_default', sa.Boolean(),
        server_default=sa.text('false'), nullable=False))
    op.execute(
        "CREATE OR REPLACE FUNCTION vouchers_reverse_charge_frozen() "
        "RETURNS trigger AS $$ "
        "BEGIN "
        "  IF OLD.status <> 'draft' "
        "     AND NEW.reverse_charge IS DISTINCT FROM OLD.reverse_charge THEN "
        "    RAISE EXCEPTION 'reverse_charge of a posted voucher is immutable "
        "(plan 0018 E-C1). Correct it by cancel/reverse.'; "
        "  END IF; "
        "  RETURN NEW; "
        "END; "
        "$$ LANGUAGE plpgsql")
    op.execute(
        "CREATE TRIGGER trg_vouchers_reverse_charge_frozen "
        "BEFORE UPDATE OF reverse_charge ON vouchers "
        "FOR EACH ROW EXECUTE FUNCTION vouchers_reverse_charge_frozen()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_vouchers_reverse_charge_frozen "
               "ON vouchers")
    op.execute("DROP FUNCTION IF EXISTS vouchers_reverse_charge_frozen()")
    op.drop_column('parties', 'reverse_charge_default')
    op.drop_column('vouchers', 'reverse_charge')
