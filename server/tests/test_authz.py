"""Unit tests for the role→permission resolution (B2.6)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from app.services import authz


@dataclass
class _Mem:
    role: str
    status: str
    company_id: Optional[uuid.UUID]
    org_id: uuid.UUID = uuid.uuid4()
    id: uuid.UUID = uuid.uuid4()
    user_id: uuid.UUID = uuid.uuid4()


COMP_A, COMP_B = uuid.uuid4(), uuid.uuid4()


def test_org_admin_has_all_permissions_org_wide():
    mems = [_Mem(role="org_admin", status="active", company_id=None)]
    perms = authz.permissions_for(mems, active_company_id=COMP_A)
    assert authz.USERS_MANAGE in perms and authz.ORG_MANAGE in perms
    assert authz.DOCUMENTS_WRITE in perms


def test_accountant_scoped_to_their_company_only():
    mems = [_Mem(role="accountant", status="active", company_id=COMP_A)]
    # acting in their company → document perms
    assert authz.DOCUMENTS_WRITE in authz.permissions_for(mems, COMP_A)
    # acting in another company → nothing (cross-company denied)
    assert authz.permissions_for(mems, COMP_B) == set()
    # accountant never gets user management
    assert authz.USERS_MANAGE not in authz.permissions_for(mems, COMP_A)


def test_auditor_is_read_only():
    mems = [_Mem(role="auditor", status="active", company_id=COMP_A)]
    perms = authz.permissions_for(mems, COMP_A)
    assert authz.DOCUMENTS_READ in perms
    assert authz.DOCUMENTS_WRITE not in perms


def test_non_active_membership_grants_nothing():
    for bad in ("invited", "revoked"):
        mems = [_Mem(role="org_admin", status=bad, company_id=None)]
        assert authz.permissions_for(mems, COMP_A) == set()


# --- accounting engine permissions (C4.4 maker-checker) ---------------------
def test_accountant_is_a_maker_not_a_checker():
    """An accountant captures/edits drafts (maker) but cannot post/correct or
    control periods (checker-only)."""
    perms = authz.permissions_for(
        [_Mem(role="accountant", status="active", company_id=COMP_A)], COMP_A)
    assert authz.VOUCHERS_WRITE in perms and authz.VOUCHERS_READ in perms
    assert authz.REPORTS_READ in perms
    assert authz.VOUCHERS_POST not in perms
    assert authz.PERIODS_MANAGE not in perms


def test_finance_manager_is_a_checker():
    perms = authz.permissions_for(
        [_Mem(role="finance_manager", status="active", company_id=COMP_A)], COMP_A)
    assert {authz.VOUCHERS_POST, authz.PERIODS_MANAGE,
            authz.VOUCHERS_WRITE} <= perms


def test_org_admin_has_all_engine_permissions():
    perms = authz.permissions_for(
        [_Mem(role="org_admin", status="active", company_id=None)], COMP_A)
    assert {authz.VOUCHERS_READ, authz.VOUCHERS_WRITE, authz.VOUCHERS_POST,
            authz.PERIODS_MANAGE, authz.REPORTS_READ} <= perms


def test_auditor_reads_vouchers_and_reports_only():
    perms = authz.permissions_for(
        [_Mem(role="auditor", status="active", company_id=COMP_A)], COMP_A)
    assert authz.VOUCHERS_READ in perms and authz.REPORTS_READ in perms
    assert authz.VOUCHERS_WRITE not in perms
    assert authz.VOUCHERS_POST not in perms


def test_companies_create_is_held_by_admins_and_owners_only():
    """Plan 0020 BE1 (ADR-0041)."""
    holders = {role for role, perms in authz.ROLE_PERMISSIONS.items()
               if authz.COMPANIES_CREATE in perms}
    assert holders == {"platform_admin", "org_admin", "business_owner"}
