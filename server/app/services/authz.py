"""Role → permission mapping and permission resolution (ADR-0016, B2.6).

Permissions are evaluated **per active company** (ADR-0016 §3). A membership
grants its role's permissions either org-wide (``company_id IS NULL`` — the
Org/CA-Firm Admin) or for one company. ``permissions_for`` collapses a user's
memberships, given the active company, into the set of permissions that apply —
the authz dependency (``app.api.security.require_permission``) then checks one.

Keeping the map in code (not the DB) is deliberate: permissions change with the
product, roles rarely; the ``roles`` table is the referential catalogue, this is
the policy.
"""
from __future__ import annotations

import uuid
from typing import Iterable, Optional, Set

# --- permission vocabulary --------------------------------------------------
DOCUMENTS_READ = "documents:read"
DOCUMENTS_WRITE = "documents:write"
COMPANY_READ = "company:read"
USERS_MANAGE = "users:manage"      # invite / assign / revoke (Users & access)
ORG_MANAGE = "org:manage"          # create companies, manage the org

_ALL = {DOCUMENTS_READ, DOCUMENTS_WRITE, COMPANY_READ, USERS_MANAGE, ORG_MANAGE}
_BOOKKEEPER = {DOCUMENTS_READ, DOCUMENTS_WRITE, COMPANY_READ}

# role key -> permission set
ROLE_PERMISSIONS: dict[str, Set[str]] = {
    "platform_admin": set(_ALL),
    "org_admin": set(_ALL),
    "ca_professional": set(_BOOKKEEPER),
    "accountant": set(_BOOKKEEPER),
    "business_owner": set(_BOOKKEEPER),
    "finance_manager": set(_BOOKKEEPER),
    "data_entry_operator": set(_BOOKKEEPER),
    "auditor": {DOCUMENTS_READ, COMPANY_READ},   # read-only
}


def permissions_for(memberships: Iterable, active_company_id: Optional[uuid.UUID]
                    ) -> Set[str]:
    """Permissions the user holds in the current context.

    ``memberships`` are the user's memberships in the active org. An org-scoped
    membership (``company_id is None``) applies to every company; a per-company
    membership applies only when it matches ``active_company_id``. Only
    ``active`` memberships count — invited/revoked grant nothing.
    """
    perms: Set[str] = set()
    for mem in memberships:
        if getattr(mem, "status", None) != "active":
            continue
        if mem.company_id is None or mem.company_id == active_company_id:
            perms |= ROLE_PERMISSIONS.get(mem.role, set())
    return perms
