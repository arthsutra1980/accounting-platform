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
