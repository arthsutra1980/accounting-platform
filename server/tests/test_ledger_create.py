"""Plan 0009 BE4 — POST /api/v1/ledgers (contract C3)."""
from __future__ import annotations

import pytest

from test_accounting_api import (GSTIN_B, _create_fy, _new_client,
                                 _org_company, _signin)
from test_ledger_kinds import C1_KEYS

GSTIN_SUPPLIER = "29BBBBB0000B1ZP"   # valid checksum (Karnataka)


def _setup(client):
    org_id, company_id = _org_company(client)
    _create_fy(client)
    return org_id, company_id


def _groups(client):
    return {g["name"]: g for g in
            client.get("/api/v1/account-groups").json()["account_groups"]}


def _post(client, body):
    return client.post("/api/v1/ledgers", json=body)


def test_bank_placement_and_shape(client):
    _setup(client)
    r = _post(client, {"kind": "bank", "name": "  HDFC Current A/c "})
    assert r.status_code == 201, r.text
    led = r.json()["ledger"]
    assert set(led) == C1_KEYS
    assert led["name"] == "HDFC Current A/c"
    assert led["kind"] == "bank" and led["group_name"] == "Bank Accounts"
    assert led["nature"] == "asset" and led["is_system"] is False
    assert led["party_id"] is None and led["code"] is None
    # it now appears in GET /ledgers with the same object
    listed = {x["id"]: x for x in client.get("/api/v1/ledgers").json()["ledgers"]}
    assert listed[led["id"]] == led


def test_expense_default_and_explicit_group(client):
    _setup(client)
    groups = _groups(client)
    r = _post(client, {"kind": "expense", "name": "Rent"})
    assert r.status_code == 201, r.text
    assert r.json()["ledger"]["group_name"] == "Indirect Expenses"
    assert r.json()["ledger"]["kind"] == "expense"
    r = _post(client, {"kind": "expense", "name": "Freight inward",
                       "account_group_id": groups["Direct Expenses"]["id"]})
    assert r.status_code == 201, r.text
    assert r.json()["ledger"]["group_name"] == "Direct Expenses"


@pytest.mark.parametrize("kind,group", [("customer", "Current Assets"),
                                        ("supplier", "Current Liabilities")])
def test_party_kinds_create_party_and_ledger(client, kind, group):
    _setup(client)
    r = _post(client, {"kind": kind, "name": "Acme Traders",
                       "gstin": GSTIN_SUPPLIER, "state_code": "29"})
    assert r.status_code == 201, r.text
    led = r.json()["ledger"]
    assert led["kind"] == kind and led["group_name"] == group
    assert led["party_id"] is not None


def test_party_without_gstin_uses_state_code(client):
    _setup(client)
    r = _post(client, {"kind": "customer", "name": "Walk-in", "state_code": "07"})
    assert r.status_code == 201, r.text
    assert r.json()["ledger"]["kind"] == "customer"


def test_duplicate_name_is_409_case_and_trim_insensitive(client):
    _setup(client)
    assert _post(client, {"kind": "bank", "name": "HDFC"}).status_code == 201
    r = _post(client, {"kind": "expense", "name": "  hdfc "})
    assert r.status_code == 409 and isinstance(r.json()["detail"], str)
    # a system ledger name too
    assert _post(client, {"kind": "bank", "name": "cash"}).status_code == 409


@pytest.mark.parametrize("body", [
    {"kind": "bank", "name": "   "},
    {"kind": "bank"},
    {"kind": "bank", "name": "x" * 121},
    {"kind": "cash", "name": "Petty"},
    {"name": "No kind"},
    {"kind": "customer", "name": "Bad GST", "gstin": "27AAAAA0000A1Z6"},
    {"kind": "supplier", "name": "Bad state", "state_code": "7"},
    {"kind": "supplier", "name": "Bad state 2", "state_code": "99"},
    {"kind": "customer", "name": "No state"},
    {"kind": "expense", "name": "Bad gid", "account_group_id": "not-a-uuid"},
])
def test_422_rules(client, body):
    _setup(client)
    r = _post(client, body)
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str)


def test_expense_group_must_be_expense_nature(client):
    _setup(client)
    r = _post(client, {"kind": "expense", "name": "X",
                       "account_group_id": _groups(client)["Sales Accounts"]["id"]})
    assert r.status_code == 422


def test_cross_company_group_is_404(client):
    org_id, _a = _setup(client)
    foreign = _groups(client)["Indirect Expenses"]["id"]
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})     # active → B
    _create_fy(client)
    r = _post(client, {"kind": "expense", "name": "Rent",
                       "account_group_id": foreign})
    assert r.status_code == 404


def test_audit_row_and_auditor_forbidden(client):
    org_id, company_id = _setup(client)
    led = _post(client, {"kind": "bank", "name": "SBI"}).json()["ledger"]
    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    from sqlalchemy.orm import Session
    import uuid
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        rows = repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id), entity_type="ledger",
            entity_id=uuid.UUID(led["id"]))
    assert [r.action for r in rows] == ["ledger.create"]

    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "aud@x.com",
                      "grants": [{"company_id": company_id, "role": "auditor"}]})
    aud = _new_client(client)
    _signin(aud, "aud", "aud@x.com")
    assert _post(aud, {"kind": "bank", "name": "ICICI"}).status_code == 403
