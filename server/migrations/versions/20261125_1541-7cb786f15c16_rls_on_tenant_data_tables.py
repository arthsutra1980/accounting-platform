"""rls on tenant-data tables

Row-Level Security for the tenant-data plane (ADR-0013/0018). The DB-layer
backstop: even if the application forgets a WHERE clause, Postgres filters every
tenant-data row to the session's active org + company.

**Convention for every future tenant-data table** (vouchers, ledgers, …):
  1. Carry ``org_id`` + ``company_id`` columns.
  2. ``ENABLE`` *and* ``FORCE`` ROW LEVEL SECURITY (FORCE so the table owner —
     which the app connects as — is subject to the policy too; without FORCE the
     owner bypasses RLS and the isolation guarantee is silently lost).
  3. One ``FOR ALL`` policy using the two GUCs below, with a matching
     ``WITH CHECK`` so writes cannot escape the active tenant either.
Identity-plane tables (users/organizations/companies/memberships/
user_invitations) are deliberately NOT under tenant RLS — they define tenancy
and are enforced in application code (the two-plane model, ADR-0018).

The GUCs are set per transaction by ``app.adapters.persistence.db.set_rls_context``
via ``set_config('app.current_org_id'|'app.current_company_id', …, true)``.
``NULLIF(…, '')`` maps an unset/blank GUC to SQL NULL, so a request with no
tenant context (e.g. an identity-plane route, or a direct query with no GUCs)
matches no rows rather than erroring on an empty-string uuid cast.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '7cb786f15c16'
down_revision: Union[str, None] = 'b4707a364342'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The tenant predicate, reused for USING and WITH CHECK.
_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")

# Tables this migration puts under tenant RLS. Append future tenant-data tables
# here (or in their own migration following the same convention).
_TENANT_TABLES = ("documents",)


def upgrade() -> None:
    for table in _TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"FOR ALL USING ({_TENANT_PREDICATE}) "
            f"WITH CHECK ({_TENANT_PREDICATE})")


def downgrade() -> None:
    for table in _TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
