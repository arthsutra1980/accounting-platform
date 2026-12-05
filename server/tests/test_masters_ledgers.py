"""Plan 0011 BE6 — M3 create / M4 rename+move / M8 delete ledgers."""
from __future__ import annotations

import uuid

import pytest

from test_accounting_api import GSTIN_B, _new_client, _signin
from test_entry_contract import C1_LEDGER_KEYS
from test_fy_routes import _audit_rows
from test_ledger_balances import _journal, _make_ledger
from test_opening_balances import _books

from app.services import masters as ms


def _groups(client):
    return {g["name"]: g["id"] for g in
            client.get("/api/v1/account-groups").json()["account_groups"]}


def _create(client, name, group_id):
    return client.post("/api/v1/masters/ledgers",
                       json={"name": name, "account_group_id": group_id})


def _patch(client, lid, body):
    return client.patch(f"/api/v1/masters/ledgers/{lid}", json=body)


def _delete(client, lid):
    return client.delete(f"/api/v1/masters/ledgers/{lid}")


def _env(client):
    org, co, fy, ids = _books(client)
    return {"org": org, "company": co, "fy": fy, "ids": ids,
            "groups": _groups(client)}


def test_create_kind_from_group_and_audit(client, engine):
    env = _env(client)
    r = _create(client, "  Furniture & Fixtures ", env["groups"]["Fixed Assets"])
    assert r.status_code == 201, r.text
    led = r.json()["ledger"]
    assert set(led) == C1_LEDGER_KEYS
    assert (led["name"], led["kind"], led["group_name"], led["nature"]) == (
        "Furniture & Fixtures", "other", "Fixed Assets", "asset")
    r = _create(client, "Petty Cash", env["groups"]["Cash-in-Hand"])
    assert r.status_code == 201 and r.json()["ledger"]["kind"] == "cash"
    [row] = [a for a in _audit_rows(engine, env, "ledger.create")
             if a.entity_id == uuid.UUID(led["id"])]
    assert row.after_json == {"id": led["id"], "name": "Furniture & Fixtures",
                              "kind": "other",
                              "account_group_id": led["account_group_id"],
                              "party_id": None, "source": "masters"}


@pytest.mark.parametrize("name,detail", [
    ("hdfc", "a ledger named 'HDFC' already exists"),
    ("CASH", "a ledger named 'Cash' already exists"),
    ("acme", "a party named 'Acme' already exists")])
def test_create_duplicate_any_case_is_409(client, name, detail):
    env = _env(client)
    r = _create(client, name, env["groups"]["Fixed Assets"])
    assert (r.status_code, r.json()["detail"]) == (409, detail)


@pytest.mark.parametrize("name", ["Purchase GST 18%", "sales gst 5%",
                                  "Purchase exempted"])
def test_create_reserved_nominal_is_409(client, name):
    env = _env(client)
    r = _create(client, name, env["groups"]["Fixed Assets"])
    assert r.status_code == 409
    assert r.json()["detail"] == (
        f"'{name}' is reserved for invoices booked from the inbox")


@pytest.mark.parametrize("body", [
    {"name": "X"}, {"name": "", "account_group_id": None},
    {"name": "Y", "account_group_id": "not-a-uuid"},
    {"name": "A\nB", "account_group_id": "GID"},
    {"name": "x" * 121, "account_group_id": "GID"},
    {"name": 5, "account_group_id": "GID"},
    {"name": "Z", "account_group_id": "GID", "kind": "bank"},
    ["not", "an", "object"]])
def test_create_422(client, body):
    env = _env(client)
    if isinstance(body, dict) and body.get("account_group_id") == "GID":
        body = {**body, "account_group_id": env["groups"]["Fixed Assets"]}
    r = client.post("/api/v1/masters/ledgers", json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


PARTIES_ONLY = ("Sundry Debtors and Sundry Creditors hold parties only. "
                "Add a customer or supplier from Parties.")


@pytest.mark.parametrize("sub", ["Sundry Debtors", "Sundry Creditors"])
def test_sundry_groups_take_no_plain_ledgers(client, sub):
    """Plan 0016 BE3 (ADR-0036): M3 create and M4 move are refused; M5 still
    files a new customer / supplier there."""
    env = _env(client)
    gid = env["groups"][sub]
    r = _create(client, "Office Deposit", gid)
    assert (r.status_code, r.json()["detail"]) == (409, PARTIES_ONLY)

    plain = _create(client, "Office Deposit",
                    env["groups"]["Current Assets"]).json()["ledger"]
    r = _patch(client, plain["id"], {"account_group_id": gid})
    assert (r.status_code, r.json()["detail"]) == (409, PARTIES_ONLY)

    kind = "customer" if sub == "Sundry Debtors" else "supplier"
    r = client.post("/api/v1/parties",
                    json={"party_type": kind, "name": "New Party",
                          "state_code": "07"})
    assert r.status_code == 201, r.text
    new = r.json()["party"]["ledger_id"]
    rows = client.get("/api/v1/ledgers").json()["ledgers"]
    [led] = [x for x in rows if x["id"] == new]
    assert led["group_name"] == sub and led["account_group_id"] == gid


def test_create_in_foreign_group_is_404(client):
    env = _env(client)
    foreign = env["groups"]["Fixed Assets"]
    client.post(f"/api/v1/orgs/{env['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    assert _create(client, "Desk", foreign).status_code == 404


def test_rename_and_move_rules(client, engine):
    env = _env(client)
    g, ids = env["groups"], env["ids"]
    fur = _create(client, "Furniture", g["Fixed Assets"]).json()["ledger"]["id"]

    # case-only rename of itself is fine; no change → 200, no audit
    r = _patch(client, fur, {"name": "FURNITURE"})
    assert r.status_code == 200 and r.json()["ledger"]["name"] == "FURNITURE"
    n = len(_audit_rows(engine, env, "ledger.update"))
    r = _patch(client, fur, {"name": "FURNITURE",
                             "account_group_id": g["Fixed Assets"]})
    assert r.status_code == 200
    assert _patch(client, fur, {}).status_code == 200
    assert len(_audit_rows(engine, env, "ledger.update")) == n

    # collisions
    assert _patch(client, fur, {"name": "hdfc"}).status_code == 409
    assert _patch(client, fur, {"name": "Sales GST 12%"}).status_code == 409

    # move while unused → kind recomputed; audit records only changed fields
    r = _patch(client, fur, {"account_group_id": g["Cash-in-Hand"]})
    assert r.status_code == 200 and r.json()["ledger"]["kind"] == "cash"
    r = _patch(client, fur, {"account_group_id": g["Investments"]})
    assert r.json()["ledger"]["kind"] == "other"
    last = _audit_rows(engine, env, "ledger.update")[0]
    assert last.before_json == {"account_group_id": g["Cash-in-Hand"]}
    assert last.after_json == {"account_group_id": g["Investments"]}

    # once posted: rename only
    _journal(client, env["fy"], "2026-05-01", fur, ids["hdfc"], "100.00")
    r = _patch(client, fur, {"account_group_id": g["Fixed Assets"]})
    assert r.status_code == 409 and r.json()["detail"] == ms.MSG_MOVE_USED
    r = _patch(client, fur, {"name": "Furniture & Fixtures"})
    assert r.status_code == 200
    assert r.json()["ledger"]["name"] == "Furniture & Fixtures"


def test_m4_refusals(client, engine):
    env = _env(client)
    org, co, ids = env["org"], env["company"], env["ids"]
    nominal = _make_ledger(engine, org, co, "Purchase GST 18%",
                           "Purchase Accounts")
    for lid, msg in ((ids["cash"], ms.MSG_SYSTEM),
                     (ids["acme"], ms.MSG_PARTY_LEDGER_EDIT),
                     (nominal, ms.MSG_NOMINAL)):
        for body in ({"name": "New name"},
                     {"account_group_id": env["groups"]["Investments"]}):
            r = _patch(client, lid, body)
            assert (r.status_code, r.json()["detail"]) == (409, msg)
    assert _patch(client, str(uuid.uuid4()), {"name": "x"}).status_code == 404
    assert _patch(client, "nope", {"name": "x"}).status_code == 404
    assert _patch(client, ids["hdfc"], {"code": "X"}).status_code == 422


def test_delete_rules(client, engine):
    env = _env(client)
    org, co, ids, g = env["org"], env["company"], env["ids"], env["groups"]
    fur = _create(client, "Furniture", g["Fixed Assets"]).json()["ledger"]["id"]
    assert _delete(client, fur).status_code == 204
    names = {x["name"] for x in
             client.get("/api/v1/ledgers").json()["ledgers"]}
    assert "Furniture" not in names
    [row] = _audit_rows(engine, env, "ledger.delete")
    assert row.before_json["name"] == "Furniture"
    assert _delete(client, fur).status_code == 404

    draft_only = _create(client, "Desk", g["Fixed Assets"]).json()["ledger"]["id"]
    _journal(client, env["fy"], "2026-05-01", draft_only, ids["hdfc"], "1.00",
             post=False)
    nominal = _make_ledger(engine, org, co, "Sales GST 5%", "Sales Accounts")
    for lid, msg in ((ids["cash"], ms.MSG_SYSTEM),
                     (ids["acme"], ms.MSG_PARTY_LEDGER_DELETE),
                     (draft_only, ms.MSG_LEDGER_IN_USE)):
        r = _delete(client, lid)
        assert (r.status_code, r.json()["detail"]) == (409, msg)
    assert _delete(client, nominal).status_code == 204   # unused nominal


@pytest.mark.parametrize("role,code", [("data_entry_operator", 403),
                                       ("auditor", 403), ("accountant", 201)])
def test_write_permission(client, role, code):
    env = _env(client)
    client.post(f"/api/v1/orgs/{env['org']}/invitations",
                json={"email": "w@x.com",
                      "grants": [{"company_id": env["company"], "role": role}]})
    w = _new_client(client)
    _signin(w, "w", "w@x.com")
    assert _create(w, "Desk", env["groups"]["Fixed Assets"]).status_code == code
    if code == 403:
        assert _patch(w, env["ids"]["hdfc"], {"name": "x"}).status_code == 403
        assert _delete(w, env["ids"]["rent"]).status_code == 403
