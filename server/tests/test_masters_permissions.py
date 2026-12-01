"""Plan 0011 BE1 — permission ``masters:write`` (contract M10, ADR-0029)."""
from __future__ import annotations

import pytest

from app.services import authz

from test_accounting_api import _new_client, _org_company, _signin

HOLDERS = {"platform_admin", "org_admin", "ca_professional", "accountant",
           "business_owner", "finance_manager"}


def test_every_role_is_enumerated_for_masters_write():
    assert set(authz.ROLE_PERMISSIONS) == HOLDERS | {"data_entry_operator",
                                                     "auditor"}
    holders = {role for role, perms in authz.ROLE_PERMISSIONS.items()
               if authz.MASTERS_WRITE in perms}
    assert holders == HOLDERS


def test_accountant_differs_from_data_entry_operator_only_by_masters():
    acc = authz.ROLE_PERMISSIONS["accountant"]
    deo = authz.ROLE_PERMISSIONS["data_entry_operator"]
    assert acc != deo
    assert acc - deo == {authz.MASTERS_WRITE} and deo <= acc


def test_masters_readers_hold_reports_read():
    for role, perms in authz.ROLE_PERMISSIONS.items():
        assert authz.REPORTS_READ in perms, role


@pytest.mark.parametrize("role,has", [
    ("accountant", True), ("data_entry_operator", False), ("auditor", False),
    ("business_owner", True), ("finance_manager", True),
    ("ca_professional", True)])
def test_me_lists_masters_write(client, role, has):
    org_id, company_id = _org_company(client)
    me = client.get("/api/v1/auth/me").json()
    assert authz.MASTERS_WRITE in me["permissions"]          # org admin
    assert me["permissions"] == sorted(me["permissions"])

    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "worker@x.com",
                      "grants": [{"company_id": company_id, "role": role}]})
    worker = _new_client(client)
    _signin(worker, "worker", "worker@x.com")
    perms = worker.get("/api/v1/auth/me").json()["permissions"]
    assert (authz.MASTERS_WRITE in perms) is has
    assert set(perms) == authz.ROLE_PERMISSIONS[role]
