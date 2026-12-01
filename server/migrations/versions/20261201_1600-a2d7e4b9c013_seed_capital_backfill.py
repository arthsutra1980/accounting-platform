"""backfill the system Capital ledger (plan 0010 BE10)

Data-only. New companies get it from the masters seed (``app.domain.coa``);
this backfills every company that already has a ``Capital Account`` group:

  * ledger ``Capital`` (code ``CAPITAL``, is_system) under Capital Account

``INSERT … SELECT … WHERE NOT EXISTS`` keyed like the seed (by code — and not
when a ledger called "Capital" already exists, which would clash with
``uq_ledgers_company_name``), so it is idempotent.

**RLS.** Same handling as ``f1a6c3d8e297`` / ``d4e8b1c7a920``: FORCE ROW LEVEL
SECURITY is lifted around the data steps and restored in the same transaction.

Downgrade removes the ledger only where nothing references it.

Revision ID: a2d7e4b9c013
Revises: f1a6c3d8e297
Create Date: 2026-12-01 16:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a2d7e4b9c013'
down_revision: Union[str, None] = 'f1a6c3d8e297'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_TABLES = ("account_groups", "ledgers", "voucher_lines", "ledger_entries")


def _no_force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")


def _force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _no_force()
    op.execute("""
        INSERT INTO ledgers (org_id, company_id, account_group_id, name, code,
                             is_system)
        SELECT g.org_id, g.company_id, g.id, 'Capital', 'CAPITAL', true
        FROM account_groups g
        WHERE g.name = 'Capital Account'
          AND NOT EXISTS (
            SELECT 1 FROM ledgers l
            WHERE l.company_id = g.company_id
              AND (l.code = 'CAPITAL' OR l.name = 'Capital'))
    """)
    _force()


def downgrade() -> None:
    _no_force()
    op.execute("""
        DELETE FROM ledgers l
        WHERE l.code = 'CAPITAL' AND l.is_system
          AND NOT EXISTS (SELECT 1 FROM voucher_lines vl WHERE vl.ledger_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM ledger_entries le WHERE le.ledger_id = l.id)
    """)
    _force()
