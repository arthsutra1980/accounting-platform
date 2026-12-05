"""Sundry Debtors / Sundry Creditors become built-in sub-groups (plan 0016 BE2,
ADR-0036)

Data-only. New companies get both from the masters seed (``app.domain.coa``,
BE1); this backfills every company that has the parent group:

  * group ``Sundry Debtors``   (asset, parent Current Assets, is_system)
  * group ``Sundry Creditors`` (liability, parent Current Liabilities,
    is_system)
  * the party ledgers sitting in the control ledger's group, then the control
    ledger (``SUNDRY_DEBTORS`` / ``SUNDRY_CREDITORS``), move into the sub-group.
    Customers vs suppliers are split by where they sit now (the
    ``_ControlGroups`` rule), not by ``party_type``.

Only ``ledgers.account_group_id`` (+ ``updated_at``) changes on a ledger; ids,
names, codes, vouchers and ledger entries are untouched, so report totals can't
change. Every statement is guarded, so a second run changes nothing.

**Collisions fail loudly** (nothing is changed): a group already using a
sub-group's name (compared as the app does, ignoring case and outer spaces) is
adopted only when it is spelled exactly, sits under the right parent, has no
sub-groups and holds no plain ledger other than the control ledger. Anything
else must be renamed or emptied by hand first.

**RLS.** Both tables are under FORCE ROW LEVEL SECURITY and a migration sets no
tenant, so FORCE is lifted around the data steps and restored in the same
transaction (same as ``d4e8b1c7a920``).

Downgrade moves every ledger in each sub-group back to its parent and deletes
the sub-group once it has no ledgers and no child groups (including one the
upgrade adopted). Run Alembic only with an explicit local DATABASE_URL.

Revision ID: a4c9e1f7b3d5
Revises: d2a6f8c4b1e7
Create Date: 2026-12-06 10:00:00
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'a4c9e1f7b3d5'
down_revision: Union[str, None] = 'd2a6f8c4b1e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_log = logging.getLogger("alembic.runtime.migration")

_RLS_TABLES = ("account_groups", "ledgers")
# (sub-group, parent group, nature, control ledger code)
_PAIRS = (
    ("Sundry Debtors", "Current Assets", "asset", "SUNDRY_DEBTORS"),
    ("Sundry Creditors", "Current Liabilities", "liability",
     "SUNDRY_CREDITORS"),
)

# Party ledgers that ended up in neither sub-group.
_LEFT_OUTSIDE = """
    SELECT count(*) FROM ledgers l
    WHERE l.party_id IS NOT NULL
      AND NOT EXISTS (
        SELECT 1 FROM account_groups s
        JOIN account_groups p ON p.id = s.parent_id
        WHERE s.id = l.account_group_id
          AND (s.name, p.name) IN (('Sundry Debtors', 'Current Assets'),
                                   ('Sundry Creditors', 'Current Liabilities')))
"""


def _no_force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")


def _force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def _check_collisions(sub: str, parent: str, code: str) -> None:
    op.execute(f"""
        DO $$
        DECLARE offenders text;
        BEGIN
          SELECT string_agg(
                   format('company %s, group "%s" (id %s)',
                          g.company_id, g.name, g.id), '; '
                   ORDER BY g.company_id, g.name)
          INTO offenders
          FROM account_groups p
          JOIN account_groups g ON g.company_id = p.company_id
          WHERE p.name = '{parent}'
            AND lower(btrim(g.name)) = lower('{sub}')
            AND (g.name <> '{sub}'
                 OR g.parent_id IS DISTINCT FROM p.id
                 OR EXISTS (SELECT 1 FROM account_groups c
                            WHERE c.parent_id = g.id)
                 OR EXISTS (SELECT 1 FROM ledgers l
                            WHERE l.account_group_id = g.id
                              AND l.party_id IS NULL
                              AND l.code IS DISTINCT FROM '{code}'));
          IF offenders IS NOT NULL THEN
            RAISE EXCEPTION 'plan 0016 migration aborted, nothing was changed. The built-in group "{sub}" must sit under "{parent}" with no sub-groups and no non-party ledgers. Rename, move or empty these by hand, then rerun: %', offenders;
          END IF;
        END $$
    """)


def _create_or_adopt(sub: str, parent: str, nature: str) -> None:
    op.execute(f"""
        UPDATE account_groups g SET is_system = true, updated_at = now()
        FROM account_groups p
        WHERE p.name = '{parent}' AND g.company_id = p.company_id
          AND g.parent_id = p.id AND g.name = '{sub}' AND NOT g.is_system
    """)
    op.execute(f"""
        INSERT INTO account_groups (org_id, company_id, parent_id, name,
                                    nature, is_system)
        SELECT p.org_id, p.company_id, p.id, '{sub}', '{nature}', true
        FROM account_groups p
        WHERE p.name = '{parent}'
          AND NOT EXISTS (
            SELECT 1 FROM account_groups g
            WHERE g.company_id = p.company_id AND g.name = '{sub}')
    """)


def _move_ledgers(sub: str, parent: str, code: str) -> None:
    target = f"""
        FROM ledgers c, account_groups s, account_groups p
        WHERE c.code = '{code}' AND s.company_id = c.company_id
          AND s.name = '{sub}' AND s.parent_id = p.id AND p.name = '{parent}'
    """
    # parties first: they are found by the control ledger's *current* group
    op.execute(f"""
        UPDATE ledgers l SET account_group_id = s.id, updated_at = now()
        {target}
          AND l.company_id = c.company_id AND l.party_id IS NOT NULL
          AND l.account_group_id = c.account_group_id
          AND l.account_group_id <> s.id
    """)
    op.execute(f"""
        UPDATE ledgers l SET account_group_id = s.id, updated_at = now()
        {target}
          AND l.id = c.id AND l.account_group_id <> s.id
    """)


def upgrade() -> None:
    _no_force()
    for sub, parent, _nature, code in _PAIRS:
        _check_collisions(sub, parent, code)
    for sub, parent, nature, code in _PAIRS:
        _create_or_adopt(sub, parent, nature)
        _move_ledgers(sub, parent, code)
    left = op.get_bind().execute(sa.text(_LEFT_OUTSIDE)).scalar()
    op.execute(f"""
        DO $$ BEGIN
          RAISE NOTICE 'plan 0016: % party ledger(s) left outside the Sundry sub-groups', {int(left or 0)};
        END $$
    """)
    # server notices are not shown by the alembic CLI, so log it too
    _log.info("plan 0016: %s party ledger(s) left outside the Sundry "
              "sub-groups", left or 0)
    _force()


def downgrade() -> None:
    _no_force()
    for sub, parent, _nature, _code in _PAIRS:
        op.execute(f"""
            UPDATE ledgers l SET account_group_id = p.id, updated_at = now()
            FROM account_groups s, account_groups p
            WHERE l.account_group_id = s.id AND s.parent_id = p.id
              AND s.name = '{sub}' AND s.is_system AND p.name = '{parent}'
        """)
        op.execute(f"""
            DELETE FROM account_groups s USING account_groups p
            WHERE s.parent_id = p.id AND p.name = '{parent}'
              AND s.name = '{sub}' AND s.is_system
              AND NOT EXISTS (SELECT 1 FROM ledgers l
                              WHERE l.account_group_id = s.id)
              AND NOT EXISTS (SELECT 1 FROM account_groups c
                              WHERE c.parent_id = s.id)
        """)
    _force()
