"""case-insensitive unique names + one party per GSTIN (plan 0011 BE2)

Replaces the exact-match ``uq_ledgers_company_name`` / ``uq_parties_company_name``
constraints with unique indexes on ``(company_id, lower(name))``, normalises
stored party GSTINs (upper-case, no whitespace) and adds a partial unique index
``parties (company_id, gstin) WHERE gstin IS NOT NULL AND gstin <> ''``
(ADR-0029 addendum (c): one party per GSTIN per company).

**Pre-flight.** Existing data that would violate the new rules is NEVER merged
or renamed automatically: if any company holds two ledgers / two parties whose
names differ only by case, or two parties whose GSTINs are equal once
normalised, the upgrade aborts (the transaction rolls back) with a message
listing every offending company id and value. Fix those rows by hand, then rerun.

**RLS.** Same handling as ``a2d7e4b9c013``: FORCE ROW LEVEL SECURITY is lifted
around the cross-tenant reads/updates and restored in the same transaction.

Downgrade restores the exact-match constraints (only possible while no two names
differ by case only — they could not, before this revision). The GSTIN
normalisation is one-way (the normalised value is the same GSTIN).

Revision ID: c7e3f1a9b2d4
Revises: a2d7e4b9c013
Create Date: 2026-12-01 18:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7e3f1a9b2d4'
down_revision: Union[str, None] = 'a2d7e4b9c013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_TABLES = ("ledgers", "parties")

# the GSTIN as compared/stored everywhere (app.domain.party_fields)
_NORM_GSTIN = r"upper(regexp_replace(gstin, '\s', '', 'g'))"

_DUP_NAMES = """
    SELECT company_id, lower(name) AS folded,
           string_agg(name, ' | ' ORDER BY name) AS names
    FROM {table}
    GROUP BY company_id, lower(name)
    HAVING count(*) > 1
    ORDER BY company_id, folded
"""

_DUP_GSTINS = f"""
    SELECT company_id, {_NORM_GSTIN} AS gstin,
           string_agg(name, ' | ' ORDER BY name) AS names
    FROM parties
    WHERE gstin IS NOT NULL AND {_NORM_GSTIN} <> ''
    GROUP BY company_id, {_NORM_GSTIN}
    HAVING count(*) > 1
    ORDER BY company_id, gstin
"""


def _no_force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")


def _force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def _preflight() -> None:
    conn = op.get_bind()
    problems: list[str] = []
    for table in ("ledgers", "parties"):
        for company_id, _folded, names in conn.execute(
                sa.text(_DUP_NAMES.format(table=table))):
            problems.append(
                f"{table}: company {company_id} has names differing only by "
                f"case: {names}")
    for company_id, gstin, names in conn.execute(sa.text(_DUP_GSTINS)):
        problems.append(
            f"parties: company {company_id} has GSTIN {gstin} on more than one "
            f"party: {names}")
    if problems:
        raise RuntimeError(
            "plan 0011 migration aborted — duplicates must be resolved by hand "
            "first (nothing was changed):\n  " + "\n  ".join(problems))


def upgrade() -> None:
    _no_force()
    _preflight()
    op.execute(f"""
        UPDATE parties SET gstin = {_NORM_GSTIN}
        WHERE gstin IS NOT NULL AND gstin <> {_NORM_GSTIN}
    """)
    _force()

    op.drop_constraint("uq_ledgers_company_name", "ledgers", type_="unique")
    op.drop_constraint("uq_parties_company_name", "parties", type_="unique")
    op.create_index("uq_ledgers_company_lower_name", "ledgers",
                    ["company_id", sa.text("lower(name)")], unique=True)
    op.create_index("uq_parties_company_lower_name", "parties",
                    ["company_id", sa.text("lower(name)")], unique=True)
    op.create_index("uq_parties_company_gstin", "parties",
                    ["company_id", "gstin"], unique=True,
                    postgresql_where=sa.text("gstin IS NOT NULL AND gstin <> ''"))


def downgrade() -> None:
    op.drop_index("uq_parties_company_gstin", table_name="parties")
    op.drop_index("uq_parties_company_lower_name", table_name="parties")
    op.drop_index("uq_ledgers_company_lower_name", table_name="ledgers")
    op.create_unique_constraint("uq_parties_company_name", "parties",
                                ["company_id", "name"])
    op.create_unique_constraint("uq_ledgers_company_name", "ledgers",
                                ["company_id", "name"])
