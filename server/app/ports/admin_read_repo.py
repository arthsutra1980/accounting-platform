"""Port: cross-organization reads for the platform admin area (plan 0023 AC5).

**Identity plane only** (organizations, companies, users, memberships — no RLS).
Nothing here may read a tenant table: those are reached company by company under
``work(org, company)``. The rows are read models, ready to serialise.
"""
from __future__ import annotations

import uuid
from typing import List, Optional, Protocol, Tuple


class AdminReadRepo(Protocol):
    def overview(self) -> dict:
        """``{orgs: {total, suspended}, companies: {total}, users: {total,
        suspended, platform_admins}}``."""
        ...

    def list_orgs(self, *, q: Optional[str], status: Optional[str],
                  limit: int, offset: int) -> Tuple[List[dict], int]:
        """By name. Returns (the page, the total matching)."""
        ...

    def org_summary(self, org_id: uuid.UUID) -> Optional[dict]:
        """One row of ``list_orgs``."""
        ...

    def org_companies(self, org_id: uuid.UUID) -> List[dict]: ...

    def companies(self, org_id: Optional[uuid.UUID] = None) -> List[dict]:
        """Every company (of one org, or of all), suspended orgs included:
        ``{org_id, org_name, org_status, company_id, company_name}`` with UUID
        ids, by org then company name. The list a cross-tenant read walks."""
        ...

    def org_members(self, org_id: uuid.UUID) -> List[dict]:
        """One row per membership."""
        ...

    def list_users(self, *, q: Optional[str], status: Optional[str],
                   limit: int, offset: int) -> Tuple[List[dict], int]:
        """By email; ``q`` matches email or name."""
        ...

    def user_summary(self, user_id: uuid.UUID) -> Optional[dict]:
        """One row of ``list_users``."""
        ...

    def user_memberships(self, user_id: uuid.UUID) -> List[dict]: ...
