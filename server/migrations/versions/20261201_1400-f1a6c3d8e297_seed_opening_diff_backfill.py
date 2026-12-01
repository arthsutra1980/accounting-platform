"""backfill the Opening Balance Difference system ledger (plan 0010 BE2, K12)

Data-only. New companies get it from the masters seed (``app.domain.coa``,
plan 0010 BE1); this backfills every company that already has a
``Capital Account`` group:

  * ledger ``Opening Balance Difference`` (code ``OPENING_DIFF``, is_system)
    under Capital Account (equity)

``INSERT … SELECT … WHERE NOT EXISTS`` keyed the way the seed is (by code — and
not when a ledger with that name already exists, which would clash with
``uq_ledgers_company_name``), so it is idempotent and safe on a company the new
seed already covered.

**RLS.** Same handling as ``d4e8b1c7a920``: the tables are under FORCE ROW LEVEL
SECURITY and a migration sets no tenant, so FORCE is lifted around the data
steps (the owner then bypasses RLS) and restored in the same transaction.

Downgrade removes the ledger only where nothing references it (no voucher line,
no ledger entry).

Revision ID: f1a6c3d8e297
Revises: d4e8b1c7a920
Create Date: 2026-12-01 14:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f1a6c3d8e297'
down_revision: Union[str, None] = 'd4e8b1c7a920'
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
        SELECT g.org_id, g.company_id, g.id, 'Opening Balance Difference',
               'OPENING_DIFF', true
        FROM account_groups g
        WHERE g.name = 'Capital Account'
          AND NOT EXISTS (
            SELECT 1 FROM ledgers l
            WHERE l.company_id = g.company_id
              AND (l.code = 'OPENING_DIFF'
                   OR l.name = 'Opening Balance Difference'))
    """)
    _force()


def downgrade() -> None:
    _no_force()
    op.execute("""
        DELETE FROM ledgers l
        WHERE l.code = 'OPENING_DIFF' AND l.is_system
          AND NOT EXISTS (SELECT 1 FROM voucher_lines vl WHERE vl.ledger_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM ledger_entries le WHERE le.ledger_id = l.id)
    """)
    _force()
