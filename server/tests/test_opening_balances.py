"""Plan 0010 BE7 — opening balances of the first FY (K7 GET / K8 PUT)."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from test_accounting_api import _create_fy, _new_client, _org_company, _signin

K7_KEYS = {"fy_id", "editable", "reason_not_editable", "voucher_id", "lines",
           "total_debit", "total_credit", "difference"}
K7_LINE_KEYS = {"ledger_id", "ledger_name", "kind", "nature", "debit", "credit",
                "source"}               # plan 0012 S8
K7_DIFF_KEYS = {"ledger_id", "ledger_name", "debit", "credit"}


def _ledger(client, body):
    r = client.post("/api/v1/ledgers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ledger"]["id"]


def _books(client):
    org_id, company_id = _org_company(client)
    fy = _create_fy(client)
    by_code = {x["code"]: x["id"] for x in
               client.get("/api/v1/ledgers").json()["ledgers"] if x["code"]}
    groups = {g["name"]: g["id"] for g in
              client.get("/api/v1/account-groups").json()["account_groups"]}
    ids = {"cash": by_code["CASH"], "diff": by_code["OPENING_DIFF"],
           "retained": by_code["RETAINED_EARNINGS"],
           "hdfc": _ledger(client, {"kind": "bank", "name": "HDFC"}),
           "acme": _ledger(client, {"kind": "customer", "name": "Acme",
                                    "state_code": "27"}),
           "rent": _ledger(client, {"kind": "expense", "name": "Rent"}),
           "groups": groups}
    return org_id, company_id, fy, ids


def _lines(ids, capital="75000.00"):
    return [{"ledger_id": ids["cash"], "debit": "50000.00", "credit": "0.00"},
            {"ledger_id": ids["hdfc"], "debit": "20000.00", "credit": "0.00"},
            {"ledger_id": ids["acme"], "debit": "10000.00", "credit": "0.00"},
            {"ledger_id": ids["retained"], "debit": "0.00", "credit": capital}]


def _put(client, fy, lines):
    return client.put(f"/api/v1/financial-years/{fy}/opening-balances",
                      json={"lines": lines})


def _get(client, fy):
    r = client.get(f"/api/v1/financial-years/{fy}/opening-balances")
    assert r.status_code == 200, r.text
    return r.json()["opening"]


def _tb(client, fy):
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy}).json()[
        "trial_balance"]
    return tb, {ln["ledger_id"]: (ln["debit"], ln["credit"]) for ln in tb["lines"]
                if ln["debit"] != ln["credit"]}


def test_empty_opening_shape(client):
    _o, _c, fy, ids = _books(client)
    op = _get(client, fy)
    assert set(op) == K7_KEYS and set(op["difference"]) == K7_DIFF_KEYS
    assert op == {"fy_id": fy, "editable": True, "reason_not_editable": None,
                  "voucher_id": None, "lines": [], "total_debit": "0.00",
                  "total_credit": "0.00",
                  "difference": {"ledger_id": ids["diff"],
                                 "ledger_name": "Opening Balance Difference",
                                 "debit": "0.00", "credit": "0.00"}}


def test_set_edit_noop_and_clear(client):
    org_id, company_id, fy, ids = _books(client)
    r = _put(client, fy, _lines(ids, capital="75000.00"))
    assert r.status_code == 200, r.text
    op = r.json()["opening"]
    assert set(op) == K7_KEYS
    assert {ln["ledger_name"]: (ln["kind"], ln["debit"], ln["credit"])
            for ln in op["lines"]} == {
        "Cash": ("cash", "50000.00", "0.00"),
        "HDFC": ("bank", "20000.00", "0.00"),
        "Acme": ("customer", "10000.00", "0.00"),
        "Retained Earnings": ("other", "0.00", "75000.00")}
    for ln in op["lines"]:
        assert set(ln) == K7_LINE_KEYS
    assert (op["total_debit"], op["total_credit"]) == ("80000.00", "75000.00")
    assert op["difference"]["credit"] == "5000.00"
    assert op["difference"]["debit"] == "0.00"
    first = op["voucher_id"]

    tb, rows = _tb(client, fy)
    assert tb["balanced"] is True
    assert rows[ids["cash"]] == ("50000.00", "0.00")
    assert rows[ids["diff"]] == ("0.00", "5000.00")

    # unchanged → no-op (same voucher)
    again = _put(client, fy, _lines(ids)).json()["opening"]
    assert again["voucher_id"] == first

    # edit: balanced now → old cancelled, new posted, no difference line
    op2 = _put(client, fy, _lines(ids, capital="80000.00")).json()["opening"]
    assert op2["voucher_id"] != first
    assert op2["difference"] == {**op["difference"], "credit": "0.00"}
    old = client.get(f"/api/v1/vouchers/{first}").json()["voucher"]
    assert old["status"] == "cancelled"
    _tb2, rows = _tb(client, fy)
    assert rows[ids["retained"]] == ("0.00", "80000.00")
    assert ids["diff"] not in rows
    fys = client.get("/api/v1/financial-years").json()["financial_years"]
    assert fys[0]["opening"] == {"status": "posted",
                                 "voucher_id": op2["voucher_id"]}

    # empty → cleared
    op3 = _put(client, fy, []).json()["opening"]
    assert op3["voucher_id"] is None and op3["lines"] == []
    _tb3, rows = _tb(client, fy)
    assert rows == {}

    # audit: one opening.set per change (set, edit, clear) — not for the no-op
    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        acts = [a.action for a in repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id))]
    assert acts.count("opening.set") == 3


def test_debit_heavy_difference_goes_to_debit(client):
    _o, _c, fy, ids = _books(client)
    op = _put(client, fy, [{"ledger_id": ids["retained"], "credit": "100.00"}]
              ).json()["opening"]
    assert op["difference"]["debit"] == "100.00"


@pytest.mark.parametrize("make,needle", [
    (lambda i: [{"ledger_id": i["rent"], "debit": "10.00"}], "expense"),
    (lambda i: [{"ledger_id": i["cash"], "credit": "10.00"}],
     "Cash cannot open in credit"),
    (lambda i: [{"ledger_id": i["diff"], "debit": "10.00"}], "automatically"),
    (lambda i: [{"ledger_id": i["hdfc"], "debit": "10.00"},
                {"ledger_id": i["hdfc"], "debit": "5.00"}], "more than once"),
    (lambda i: [{"ledger_id": i["hdfc"], "debit": "10.00", "credit": "1.00"}],
     "exactly one"),
    (lambda i: [{"ledger_id": i["hdfc"], "debit": "0.00"}], "exactly one"),
    (lambda i: [{"ledger_id": i["hdfc"], "debit": "1.001"}], "2 decimal"),
    (lambda i: [{"ledger_id": i["hdfc"], "debit": "-5"}], "negative"),
    (lambda i: [{"ledger_id": str(uuid.uuid4()), "debit": "5"}], "ledger"),
])
def test_bad_lines_are_422(client, make, needle):
    _o, _c, fy, ids = _books(client)
    r = _put(client, fy, make(ids))
    assert r.status_code == 422, r.text
    assert needle in r.json()["detail"]


def test_not_editable_cases_are_409(client):
    _o, _c, fy, ids = _books(client)
    nxt = client.post("/api/v1/financial-years", json={
        "start_date": "2027-04-01", "end_date": "2028-03-31",
        "label": "FY 2027-28"}).json()["financial_year"]["id"]
    # not the earliest FY
    op = _get(client, nxt)
    assert op["editable"] is False
    assert op["reason_not_editable"] == (
        "Opening balances for this year come from closing the previous year")
    r = _put(client, nxt, _lines(ids))
    assert r.status_code == 409
    assert r.json()["detail"] == op["reason_not_editable"]

    # first month locked
    client.post(f"/api/v1/financial-years/{fy}/periods/1/lock", json={})
    op = _get(client, fy)
    assert op["editable"] is False and "Apr 2026" in op["reason_not_editable"]
    assert _put(client, fy, _lines(ids)).status_code == 409
    client.post(f"/api/v1/financial-years/{fy}/periods/1/unlock", json={})

    # closed FY
    assert client.post(f"/api/v1/financial-years/{fy}/close",
                       json={"new_fy_id": nxt}).status_code == 200
    op = _get(client, fy)
    assert op["editable"] is False and "closed" in op["reason_not_editable"]
    assert _put(client, fy, _lines(ids)).status_code == 409


def test_permissions_and_404(client):
    org_id, company_id, fy, ids = _books(client)
    assert client.get(f"/api/v1/financial-years/{uuid.uuid4()}/opening-balances"
                      ).status_code == 404
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "acc@x.com",
                      "grants": [{"company_id": company_id,
                                  "role": "accountant"}]})
    other = _new_client(client)
    _signin(other, "acc", "acc@x.com")
    assert other.get(f"/api/v1/financial-years/{fy}/opening-balances"
                     ).status_code == 200
    assert _put(other, fy, _lines(ids)).status_code == 403


def test_capital_can_open_in_credit(client):
    """Plan 0010 BE10: the seeded Capital ledger (kind other, equity) takes
    the owner's capital as a credit opening."""
    _o, _c, fy, ids = _books(client)
    led = {x["code"]: x for x in client.get("/api/v1/ledgers").json()["ledgers"]
           if x["code"]}
    cap = led["CAPITAL"]
    assert (cap["name"], cap["kind"], cap["nature"], cap["is_system"]) == (
        "Capital", "other", "equity", True)
    op = _put(client, fy, [
        {"ledger_id": ids["cash"], "debit": "50000.00"},
        {"ledger_id": ids["hdfc"], "debit": "20000.00"},
        {"ledger_id": ids["acme"], "debit": "10000.00"},
        {"ledger_id": cap["id"], "credit": "75000.00"}]).json()["opening"]
    assert {ln["ledger_name"]: ln["credit"] for ln in op["lines"]}[
        "Capital"] == "75000.00"
    assert op["difference"]["credit"] == "5000.00"
    tb, rows = _tb(client, fy)
    assert tb["balanced"] and rows[cap["id"]] == ("0.00", "75000.00")
