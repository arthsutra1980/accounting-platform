"""backfill Cash-in-Hand / Bank Accounts groups + Cash ledger (plan 0009 BE2)

Data-only. New companies get these from the masters seed (``app.domain.coa``,
BE1); this backfills every company that already has a ``Current Assets`` group:

  * group ``Cash-in-Hand``  (asset, parent Current Assets, is_system)
  * group ``Bank Accounts`` (asset, parent Current Assets, is_system)
  * ledger ``Cash`` (code ``CASH``, is_system) under Cash-in-Hand

Every insert is ``INSERT … SELECT … WHERE NOT EXISTS`` keyed the same way the
seed is (group by name, ledger by code — and not when a ledger called "Cash"
already exists, which would clash with ``uq_ledgers_company_name``), so it is
idempotent and safe on a company the new seed already covered.

**RLS.** These tables are under FORCE ROW LEVEL SECURITY and a migration sets no
tenant, so as the owning role every statement would match zero rows silently.
FORCE is lifted around the data steps (the owner then bypasses RLS) and restored
in the same transaction; the policies stay in place (same as ``365f1e4834e2``).

Downgrade removes only the rows this migration adds, and only when nothing
references them: the Cash ledger when no voucher line / ledger entry uses it;
each group when no ledger and no child group sits under it.

Revision ID: d4e8b1c7a920
Revises: b3f7a9d21c84
Create Date: 2026-12-01 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4e8b1c7a920'
down_revision: Union[str, None] = 'b3f7a9d21c84'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_TABLES = ("account_groups", "ledgers", "voucher_lines", "ledger_entries")
_GROUPS = ("Cash-in-Hand", "Bank Accounts")


def _no_force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")


def _force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _no_force()
    for name in _GROUPS:
        op.execute(f"""
            INSERT INTO account_groups (org_id, company_id, parent_id, name,
                                        nature, is_system)
            SELECT ca.org_id, ca.company_id, ca.id, '{name}', 'asset', true
            FROM account_groups ca
            WHERE ca.name = 'Current Assets'
              AND NOT EXISTS (
                SELECT 1 FROM account_groups g
                WHERE g.company_id = ca.company_id AND g.name = '{name}')
        """)
    op.execute("""
        INSERT INTO ledgers (org_id, company_id, account_group_id, name, code,
                             is_system)
        SELECT g.org_id, g.company_id, g.id, 'Cash', 'CASH', true
        FROM account_groups g
        WHERE g.name = 'Cash-in-Hand'
          AND EXISTS (
            SELECT 1 FROM account_groups ca
            WHERE ca.company_id = g.company_id AND ca.name = 'Current Assets')
          AND NOT EXISTS (
            SELECT 1 FROM ledgers l
            WHERE l.company_id = g.company_id
              AND (l.code = 'CASH' OR l.name = 'Cash'))
    """)
    _force()


def downgrade() -> None:
    _no_force()
    op.execute("""
        DELETE FROM ledgers l
        WHERE l.code = 'CASH' AND l.is_system
          AND NOT EXISTS (SELECT 1 FROM voucher_lines vl WHERE vl.ledger_id = l.id)
          AND NOT EXISTS (SELECT 1 FROM ledger_entries le WHERE le.ledger_id = l.id)
    """)
    for name in _GROUPS:
        op.execute(f"""
            DELETE FROM account_groups g
            WHERE g.name = '{name}' AND g.is_system
              AND NOT EXISTS (SELECT 1 FROM ledgers l
                              WHERE l.account_group_id = g.id)
              AND NOT EXISTS (SELECT 1 FROM account_groups c
                              WHERE c.parent_id = g.id)
        """)
    _force()
