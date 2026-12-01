"""Plan 0011 BE5 — M1 GET /chart-of-accounts and M2 GET /parties."""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.services.masters import position
from test_accounting_api import GSTIN_B, _new_client, _signin
from test_fy_routes import _next_fy, _read
from test_ledger_balances import _journal, _make_ledger
from test_opening_balances import _books, _ledger, _lines, _put

GSTIN_K = "29BBBBB0000B1ZP"     # valid (Karnataka)


def _chart(client, **params):
    return client.get("/api/v1/chart-of-accounts", params=params)


def _parties(client, **params):
    return client.get("/api/v1/parties", params=params)


def _rows(client, **params):
    r = _chart(client, **params)
    assert r.status_code == 200, r.text
    return {x["name"]: x for x in r.json()["chart"]["ledgers"]}, r.json()["chart"]


def test_chart_figures_totals_order_and_flags(client, engine):
    org, co, fy, ids = _books(client)
    assert _put(client, fy, _lines(ids)).status_code == 200
    _journal(client, fy, "2026-12-01", ids["rent"], ids["hdfc"], "25000.00")
    furniture = _make_ledger(engine, org, co, "Furniture", "Fixed Assets")
    nominal = _make_ledger(engine, org, co, "Purchase GST 18%",
                           "Purchase Accounts")

    rows, chart = _rows(client)
    assert chart["fy_id"] == fy and chart["fy_label"] == "FY 2026-27"
    assert chart["totals"] == {"opening_debit": "80000.00",
                               "opening_credit": "80000.00",
                               "closing_debit": "85000.00",
                               "closing_credit": "85000.00"}
    assert (rows["Cash"]["opening_net"], rows["Cash"]["closing_net"]) == (
        "50000.00", "50000.00")
    assert rows["HDFC"]["closing_net"] == "-5000.00"
    assert rows["Rent"]["opening_net"] == "0.00"
    assert rows["Cash"]["kind"] == "cash" and rows["Cash"]["is_system"]

    # order: nature, group name, ledger name
    natures = ["asset", "liability", "equity", "income", "expense"]
    keys = [(natures.index(x["nature"]), x["group_name"].casefold(),
             x["name"].casefold()) for x in chart["ledgers"]]
    assert keys == sorted(keys)

    flags = {n: (rows[n]["can_rename"], rows[n]["can_move"],
                 rows[n]["can_delete"])
             for n in ("Cash", "Acme", "HDFC", "Furniture", "Purchase GST 18%")}
    assert flags == {"Cash": (False, False, False),      # system
                     "Acme": (False, False, False),      # party ledger
                     "HDFC": (True, False, False),       # used
                     "Furniture": (True, True, True),    # unused
                     "Purchase GST 18%": (False, False, True)}  # nominal
    assert rows["Furniture"]["id"] == furniture
    assert rows["Purchase GST 18%"]["id"] == nominal


def test_fy_selection_errors(client, engine):
    org, co, fy, _ids = _books(client)
    nxt = _next_fy(client)
    assert _rows(client, fy_id=nxt)[1]["fy_id"] == nxt
    for bad in (str(uuid.uuid4()), "not-a-uuid"):
        for call in (_chart, _parties):
            r = call(client, fy_id=bad)
            assert r.status_code == 404 and isinstance(r.json()["detail"], str)
    # another company's FY → 404
    client.post(f"/api/v1/orgs/{org}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})       # active → B
    assert _chart(client, fy_id=fy).status_code == 404
    assert _parties(client, fy_id=fy).status_code == 404


def test_no_fy_is_409(client, engine):
    org, co, fy, _ids = _books(client)

    def drop(s):
        s.execute(text("DELETE FROM financial_periods"))
        s.execute(text("DELETE FROM financial_years"))
    _read(engine, {"org": org, "company": co}, drop)
    for call in (_chart, _parties):
        r = call(client)
        assert r.status_code == 409
        assert r.json()["detail"] == "This company has no financial year yet"


@pytest.mark.parametrize("role,ok", [("auditor", 200),
                                     ("data_entry_operator", 200)])
def test_readers(client, role, ok):
    org, co, _fy, _ids = _books(client)
    client.post(f"/api/v1/orgs/{org}/invitations",
                json={"email": "w@x.com",
                      "grants": [{"company_id": co, "role": role}]})
    w = _new_client(client)
    _signin(w, "w", "w@x.com")
    assert _chart(w).status_code == ok and _parties(w).status_code == ok


def test_party_lists_placement_positions_and_sums(client, engine):
    org, co, fy, ids = _books(client)        # Acme = customer, state 27
    assert _put(client, fy, _lines(ids)).status_code == 200
    beta = _ledger(client, {"kind": "supplier", "name": "Beta",
                            "gstin": GSTIN_K})
    gamma = _ledger(client, {"kind": "customer", "name": "Gamma",
                             "state_code": "07"})
    delta = _ledger(client, {"kind": "supplier", "name": "Delta",
                             "state_code": "07"})
    _ledger(client, {"kind": "customer", "name": "Epsilon", "state_code": "07"})
    # Beta: we owe 700; Gamma pays an advance of 50; Delta is paid ahead 30
    _journal(client, fy, "2026-05-01", ids["rent"], beta, "700.00")
    _journal(client, fy, "2026-05-02", ids["hdfc"], gamma, "50.00")
    _journal(client, fy, "2026-05-03", delta, ids["hdfc"], "30.00")

    # a legacy 'both' party whose ledger sits in the creditors' group
    def legacy(s):
        from app.adapters.persistence import repositories as repo
        cid = uuid.UUID(co)
        p = repo.SqlPartyRepo(s).create(org_id=uuid.UUID(org), company_id=cid,
                                        name="Zeta Legacy", party_type="both")
        cred = repo.SqlLedgerRepo(s).find_by_code(cid, "SUNDRY_CREDITORS")
        repo.SqlLedgerRepo(s).create(
            org_id=uuid.UUID(org), company_id=cid,
            account_group_id=cred.account_group_id, name="Zeta Legacy",
            party_id=p.id)
    _read(engine, {"org": org, "company": co}, legacy)

    r = _parties(client)
    assert r.status_code == 200, r.text
    body = r.json()["parties"]
    assert body["fy_id"] == fy
    cust = {x["name"]: x for x in body["customers"]}
    supp = {x["name"]: x for x in body["suppliers"]}
    assert list(cust) == ["Acme", "Epsilon", "Gamma"]
    assert list(supp) == ["Beta", "Delta", "Zeta Legacy"]
    assert not set(cust) & set(supp)
    assert {n: (x["closing_net"], x["position"]) for n, x in
            {**cust, **supp}.items()} == {
        "Acme": ("10000.00", "owes_us"), "Gamma": ("-50.00", "advance_received"),
        "Epsilon": ("0.00", "settled"), "Beta": ("-700.00", "we_owe"),
        "Delta": ("30.00", "advance_paid"), "Zeta Legacy": ("0.00", "settled")}
    assert supp["Beta"]["gstin"] == GSTIN_K and supp["Beta"]["state_code"] == "29"
    assert supp["Beta"]["state_name"] == "Karnataka"
    assert supp["Beta"]["registration_type"] == "Regular"
    assert cust["Gamma"]["gstin"] is None and cust["Gamma"]["state_name"] == "Delhi"
    assert supp["Zeta Legacy"]["state_code"] == ""
    assert supp["Zeta Legacy"]["state_name"] is None
    assert cust["Epsilon"]["can_delete"] is True
    assert cust["Acme"]["can_delete"] is False

    # Σ party closings == the party ledgers of each control group (M1)
    rows, _ = _rows(client)
    for side, group in ((cust, "Current Assets"), (supp, "Current Liabilities")):
        party_sum = sum(Decimal(x["closing_net"]) for x in side.values())
        chart_sum = sum(Decimal(x["closing_net"]) for x in rows.values()
                        if x["group_name"] == group and x["party_id"])
        assert party_sum == chart_sum


def test_position_rule():
    D = Decimal
    assert position("customer", D("1")) == "owes_us"
    assert position("customer", D("-1")) == "advance_received"
    assert position("supplier", D("-1")) == "we_owe"
    assert position("supplier", D("1")) == "advance_paid"
    assert position("supplier", D("0.00")) == "settled"
    assert position("customer", D("0.00")) == "settled"
