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
ORG_MANAGE = "org:manage"          # manage the org, edit a company profile
# Add a company to the org (plan 0020, ADR-0041). Checked without an active
# company, so only org-wide memberships count.
COMPANIES_CREATE = "companies:create"

# Change how long stored originals are kept (plan 0021, ADR-0043). Like
# companies:create it is checked without an active company, so only org-wide
# memberships count: a per-company Owner cannot change retention.
RETENTION_MANAGE = "retention:manage"

# Accounting engine (Module 6, Phase C4.4). Maker-checker (SRS §6, ADR-0016):
# the *maker* creates/edits drafts; the *checker* posts/corrects and controls
# periods. Reports (trial balance, ledger view) follow the read grant.
VOUCHERS_READ = "vouchers:read"    # view vouchers (drafts + posted)
VOUCHERS_WRITE = "vouchers:write"  # create / edit / delete a DRAFT (maker)
VOUCHERS_POST = "vouchers:post"    # post / cancel / reverse (checker)
PERIODS_MANAGE = "periods:manage"  # create FY, period lock/unlock, FY close/regen
FY_FINALIZE = "fy:finalize"        # final FY lock: irreversible (CA/Admin only)
REPORTS_READ = "reports:read"      # trial balance, ledger view
# Masters (plan 0011, ADR-0029): create/rename/move/delete ledgers and parties
# from the Masters screens. Reads use REPORTS_READ. New entry's inline ledger
# create (C3) stays on VOUCHERS_WRITE.
MASTERS_WRITE = "masters:write"
# Stock (plan 0012b, ADR-0031): create an item, map a `needs_item` inbox line.
# Held by the data-entry operator and every role that holds MASTERS_WRITE;
# changing/deleting a mapping stays MASTERS_WRITE.
STOCK_WRITE = "stock:write"

_ENGINE_ALL = {VOUCHERS_READ, VOUCHERS_WRITE, VOUCHERS_POST, PERIODS_MANAGE,
               REPORTS_READ, FY_FINALIZE, MASTERS_WRITE, STOCK_WRITE}

_ALL = {DOCUMENTS_READ, DOCUMENTS_WRITE, COMPANY_READ, USERS_MANAGE,
        ORG_MANAGE, COMPANIES_CREATE, RETENTION_MANAGE} | _ENGINE_ALL
_BOOKKEEPER = {DOCUMENTS_READ, DOCUMENTS_WRITE, COMPANY_READ}
# Maker: capture + edit drafts and read; cannot post/correct or lock periods.
_MAKER = _BOOKKEEPER | {VOUCHERS_READ, VOUCHERS_WRITE, REPORTS_READ}
# Checker: everything a maker can do, plus post/cancel/reverse + period control.
_CHECKER = _MAKER | {VOUCHERS_POST, PERIODS_MANAGE, MASTERS_WRITE,
                     STOCK_WRITE}

# No longer handed out by invitation or reassignment (plan 0023 AC6): platform
# admins are ``users.is_platform_admin``. Memberships already holding it keep
# working.
UNASSIGNABLE_ROLES = frozenset({"platform_admin"})

# role key -> permission set. FY_FINALIZE is deliberately outside _CHECKER:
# ADR-0025 #6 reserves lock authority for CA/Admin.
ROLE_PERMISSIONS: dict[str, Set[str]] = {
    "platform_admin": set(_ALL),
    "org_admin": set(_ALL),
    "ca_professional": _CHECKER | {FY_FINALIZE},
    # An accountant is a maker who may also maintain masters (plan 0011);
    # the data-entry operator stays a plain maker (read-only masters) but may
    # write stock (plan 0012b).
    "accountant": _MAKER | {MASTERS_WRITE, STOCK_WRITE},
    "business_owner": _CHECKER | {COMPANIES_CREATE, RETENTION_MANAGE},
    "finance_manager": set(_CHECKER),
    "data_entry_operator": _MAKER | {STOCK_WRITE},
    # Read-only: can view vouchers + reports, but change nothing.
    "auditor": {DOCUMENTS_READ, COMPANY_READ, VOUCHERS_READ, REPORTS_READ},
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
