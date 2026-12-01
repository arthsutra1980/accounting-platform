"""Plan 0011 BE8 — M7 GET /ledgers/{id}/statement."""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.services import trial_balance as tb
from test_accounting_api import GSTIN_B, _journal_type
from test_ledger_balances import _journal, _tb_nets
from test_opening_balances import _books, _lines, _put

KEYS = {"ledger", "fy_id", "fy_label", "from", "to", "opening_net", "rows",
        "total_debit", "total_credit", "closing_net"}
ROW_KEYS = {"date", "voucher_id", "voucher_number", "voucher_type",
            "voucher_status", "particulars", "narration", "debit", "credit",
            "running_net"}


def _st(client, lid, **params):
    return client.get(f"/api/v1/ledgers/{lid}/statement", params=params)


def _ok(client, lid, **params):
    r = _st(client, lid, **params)
    assert r.status_code == 200, r.text
    body = r.json()["statement"]
    assert set(body) == KEYS and all(set(x) == ROW_KEYS for x in body["rows"])
    # the running chain ends at the closing
    run = Decimal(body["opening_net"])
    for x in body["rows"]:
        run += Decimal(x["debit"]) - Decimal(x["credit"])
        assert Decimal(x["running_net"]) == run
    assert Decimal(body["closing_net"]) == (
        Decimal(body["opening_net"]) + Decimal(body["total_debit"])
        - Decimal(body["total_credit"]))
    return body


def _compound(client, fy, date, lines, narration=None):
    body = {"fy_id": fy, "voucher_type_id": _journal_type(client),
            "date": date, "lines": lines}
    if narration:
        body["narration"] = narration
    r = client.post("/api/v1/vouchers", json=body)
    assert r.status_code == 201, r.text
    vid = r.json()["voucher"]["id"]
    assert client.post(f"/api/v1/vouchers/{vid}/post").status_code == 200
    return vid


@pytest.fixture()
def books(client):
    org, co, fy, ids = _books(client)
    assert _put(client, fy, _lines(ids)).status_code == 200
    return {"org": org, "company": co, "fy": fy, "ids": ids}


def test_full_year_opening_not_double_counted(client, books):
    fy, ids = books["fy"], books["ids"]
    _journal(client, fy, "2026-12-01", ids["rent"], ids["hdfc"], "25000.00")
    # editing the opening (cancel + new) keeps opening rows out
    lines = _lines(ids)
    assert _put(client, fy, lines).status_code == 200
    body = _ok(client, ids["hdfc"])
    assert body["ledger"] == {"id": ids["hdfc"], "name": "HDFC",
                              "group_name": "Bank Accounts", "nature": "asset",
                              "kind": "bank"}
    assert (body["fy_id"], body["fy_label"], body["from"], body["to"]) == (
        fy, "FY 2026-27", "2026-04-01", "2027-03-31")
    assert body["opening_net"] == "20000.00"
    [row] = body["rows"]
    assert (row["voucher_type"], row["voucher_status"], row["particulars"],
            row["debit"], row["credit"], row["running_net"]) == (
        "Journal", "posted", "Rent", "0.00", "25000.00", "-5000.00")
    assert row["voucher_number"].startswith("J")
    assert body["closing_net"] == "-5000.00"
    assert _tb_nets(client, fy)[ids["hdfc"]] == body["closing_net"]
    cash = _ok(client, ids["cash"])
    assert cash["rows"] == [] and cash["opening_net"] == cash["closing_net"] == \
        "50000.00"


def test_mid_year_from_and_single_day(client, books):
    fy, ids = books["fy"], books["ids"]
    _journal(client, fy, "2026-05-01", ids["rent"], ids["hdfc"], "100.00")
    _journal(client, fy, "2026-06-01", ids["rent"], ids["hdfc"], "200.00")
    _journal(client, fy, "2026-07-01", ids["rent"], ids["hdfc"], "300.00")
    body = _ok(client, ids["hdfc"], **{"from": "2026-06-01"})
    assert body["opening_net"] == "19900.00"
    assert [x["credit"] for x in body["rows"]] == ["200.00", "300.00"]
    assert body["closing_net"] == "19400.00"
    one = _ok(client, ids["hdfc"], **{"from": "2026-06-01", "to": "2026-06-01"})
    assert [x["credit"] for x in one["rows"]] == ["200.00"]
    assert (one["opening_net"], one["closing_net"]) == ("19900.00", "19700.00")


def test_cancelled_and_reversed_vouchers(client, books):
    fy, ids = books["fy"], books["ids"]
    v = _journal(client, fy, "2026-05-10", ids["rent"], ids["hdfc"], "1000.00")
    assert client.post(f"/api/v1/vouchers/{v}/cancel",
                       json={"reason": "wrong"}).status_code == 200
    body = _ok(client, ids["hdfc"])
    statuses = [(x["voucher_id"] == v, x["voucher_status"], x["debit"],
                 x["credit"]) for x in body["rows"]]
    assert (True, "cancelled", "0.00", "1000.00") in statuses
    assert (False, "posted", "1000.00", "0.00") in statuses
    assert body["closing_net"] == "20000.00"

    r = _journal(client, fy, "2026-06-10", ids["rent"], ids["hdfc"], "500.00")
    assert client.post(f"/api/v1/vouchers/{r}/reverse",
                       json={"reversal_date": "2026-08-01",
                             "reason": "reversed"}).status_code == 200
    after = _ok(client, ids["hdfc"], **{"from": "2026-07-01"})
    assert after["opening_net"] == "19500.00"          # original before from
    assert [(x["debit"], x["voucher_status"]) for x in after["rows"]] == [
        ("500.00", "posted")]
    assert after["closing_net"] == "20000.00"


def test_same_date_ordered_by_posting_time(client, books):
    fy, ids = books["fy"], books["ids"]
    jt = _journal_type(client)

    def draft(amount):
        r = client.post("/api/v1/vouchers", json={
            "fy_id": fy, "voucher_type_id": jt, "date": "2026-05-05",
            "lines": [{"ledger_id": ids["rent"], "debit": amount},
                      {"ledger_id": ids["hdfc"], "credit": amount}]})
        return r.json()["voucher"]["id"]
    first_made, second_made = draft("1.00"), draft("2.00")
    for vid in (second_made, first_made):            # post in reverse
        assert client.post(f"/api/v1/vouchers/{vid}/post").status_code == 200
    rows = _ok(client, ids["hdfc"])["rows"]
    assert [x["voucher_id"] for x in rows] == [second_made, first_made]


def test_particulars(client, books, engine):
    fy, ids = books["fy"], books["ids"]
    acme, rent, hdfc, cash = ids["acme"], ids["rent"], ids["hdfc"], ids["cash"]
    _compound(client, fy, "2026-05-01", [            # 1 → name
        {"ledger_id": rent, "debit": "10.00"},
        {"ledger_id": hdfc, "credit": "10.00"}], narration="Rent May")
    _compound(client, fy, "2026-05-02", [            # 2 → "A, B"
        {"ledger_id": hdfc, "debit": "30.00"},
        {"ledger_id": acme, "credit": "20.00"},
        {"ledger_id": cash, "credit": "10.00"}])
    _compound(client, fy, "2026-05-03", [            # 3+ → "+N more"
        {"ledger_id": hdfc, "debit": "40.00"},
        {"ledger_id": acme, "credit": "10.00"},
        {"ledger_id": cash, "credit": "10.00"},
        {"ledger_id": rent, "credit": "10.00"},
        {"ledger_id": ids["retained"], "credit": "10.00"}])
    _compound(client, fy, "2026-05-04", [            # same ledger both sides
        {"ledger_id": hdfc, "debit": "5.00"},
        {"ledger_id": rent, "debit": "5.00"},
        {"ledger_id": hdfc, "credit": "10.00"}])
    _compound(client, fy, "2026-05-05", [            # none → type name
        {"ledger_id": hdfc, "debit": "7.00"},
        {"ledger_id": hdfc, "credit": "7.00"}])
    rows = _ok(client, hdfc, **{"from": "2026-05-01", "to": "2026-05-05"})["rows"]
    got = [(x["date"], x["particulars"]) for x in rows]
    assert got == [
        ("2026-05-01", "Rent"),
        ("2026-05-02", "Acme, Cash"),
        ("2026-05-03", "Acme, Cash +2 more"),
        ("2026-05-04", "Journal"),       # Dr line: opposite = only HDFC itself
        ("2026-05-04", "Rent"),          # Cr line: opposite = HDFC + Rent
        ("2026-05-05", "Journal"),
        ("2026-05-05", "Journal")]
    assert rows[0]["narration"] == "Rent May"


def test_row_cap(client, books, monkeypatch):
    fy, ids = books["fy"], books["ids"]
    for d in ("2026-05-01", "2026-05-02", "2026-05-03"):
        _journal(client, fy, d, ids["rent"], ids["hdfc"], "1.00")
    monkeypatch.setattr(tb, "STATEMENT_ROW_CAP", 2)
    r = _st(client, ids["hdfc"])
    assert (r.status_code, r.json()["detail"]) == (422, tb.TOO_MANY_ROWS)
    assert _st(client, ids["hdfc"], **{"to": "2026-05-02"}).status_code == 200


@pytest.mark.parametrize("params", [
    {"from": "2026-03-31"}, {"to": "2027-04-01"},
    {"from": "2026-06-01", "to": "2026-05-01"}, {"from": "01-06-2026"},
    {"to": "2026-13-01"}, {"from": "20260601"}])
def test_bad_dates_are_422(client, books, params):
    r = _st(client, books["ids"]["hdfc"], **params)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_foreign_or_unknown_ledger_and_fy_are_404(client, books):
    hdfc = books["ids"]["hdfc"]
    assert _st(client, str(uuid.uuid4())).status_code == 404
    assert _st(client, "nope").status_code == 404
    assert _st(client, hdfc, fy_id=str(uuid.uuid4())).status_code == 404
    client.post(f"/api/v1/orgs/{books['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})     # active → B
    assert _st(client, hdfc).status_code == 404
