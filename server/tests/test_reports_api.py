"""Plan 0014 step 1.4 — the report routes (R1–R3) on Fixture A."""
from __future__ import annotations

import logging
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.persistence.db import set_rls_context
from app.services import authz

from _reports_fixtures import FixtureA
from test_accounting_api import GSTIN_A, _new_client, _signin

PATHS = ("day-book", "profit-and-loss", "balance-sheet")
KEY = {"day-book": "day_book", "profit-and-loss": "profit_and_loss",
       "balance-sheet": "balance_sheet"}
FY_END = "2027-03-31"


@pytest.fixture()
def a(client):
    return FixtureA(client)


def _get(client, path, **params):
    return client.get(f"/api/v1/reports/{path}", params=params)


def _ok(client, path, **params):
    r = _get(client, path, **params)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"
    return r.json()[KEY[path]]


def test_day_book_fixture_a(a):
    full = {"fy_id": a.fy, "from": "2026-04-01", "to": FY_END}
    book = _ok(a.client, "day-book", **full)
    assert {k: v for k, v in book.items() if k != "vouchers"} == {
        **full, "q": None, "include_cancelled": True, "page": 1,
        "page_size": 100, "count": 5, "total": "993880.00"}
    assert [(v["number"], v["date"], v["amount"], v["role"], v["party"],
             v["parties"]) for v in book["vouchers"]] == [
        ("OB0001", "2026-04-01", "90000.00", "normal", None, 0),
        ("P0001", "2026-11-05", "224200.00", "normal", "Bharat Components", 1),
        ("S0001", "2026-11-10", "254880.00", "normal", "Acme Traders", 1),
        ("S0002", "2026-11-15", "212400.00", "cancelled", "Acme Traders", 1),
        ("S0003", "2026-11-15", "212400.00", "cancel_contra", "Acme Traders",
         1)]
    s2, s3 = book["vouchers"][3:]
    assert (s2["status"], s2["cancelled_by"], s3["cancelled_by"]) == (
        "cancelled", s3["id"], None)

    shown = _ok(a.client, "day-book", include_cancelled="false", **full)
    assert (shown["count"], shown["total"], shown["include_cancelled"]) == (
        3, "569080.00", False)
    assert [v["number"] for v in _ok(a.client, "day-book", q="acme", **full)[
        "vouchers"]] == ["S0001", "S0002", "S0003"]
    for literal in ("%", "_"):
        assert _ok(a.client, "day-book", q=literal, **full)["count"] == 0
    assert _ok(a.client, "day-book", q="x" * 100, **full)["count"] == 0
    second = _ok(a.client, "day-book", page=2, page_size=2, **full)
    assert [v["number"] for v in second["vouchers"]] == ["S0001", "S0002"]
    assert (second["count"], second["total"]) == (5, "993880.00")


def test_profit_and_loss_fixture_a(a):
    p = _ok(a.client, "profit-and-loss", fy_id=a.fy,
            **{"from": "2026-04-01", "to": FY_END})
    assert {k: p[k] for k in (
        "opening_stock", "closing_stock", "cogs", "gross_profit",
        "net_profit", "gross_margin_pct", "net_margin_pct", "stock_tracking",
        "stock_not_counted")} == {
        "opening_stock": "90000.00", "closing_stock": "112000.00",
        "cogs": "168000.00", "gross_profit": "48000.00",
        "net_profit": "48000.00", "gross_margin_pct": "22.22",
        "net_margin_pct": "22.22", "stock_tracking": True,
        "stock_not_counted": []}
    assert (p["revenue"]["total"], p["purchases"]["total"],
            p["direct_incomes"]) == (
        "216000.00", "190000.00", {"total": "0.00", "ledgers": []})
    assert [(x["name"], x["amount"]) for x in p["revenue"]["ledgers"]] == [
        ("Sales GST 18%", "216000.00")]


def test_balance_sheet_fixture_a(a):
    b = _ok(a.client, "balance-sheet", fy_id=a.fy, as_of=FY_END)
    assert (b["assets"]["total"], b["liabilities"]["total"],
            b["equity"]["total"], b["current_profit"], b["closing_stock"],
            b["equity_and_liabilities_total"], b["balanced"], b["difference"],
            b["opening_difference"]) == (
        "401080.00", "263080.00", "90000.00", "48000.00", "112000.00",
        "401080.00", True, "0.00", "90000.00")
    current, moved = b["assets"]["groups"]
    assert (current["name"], current["amount"], current["party_total"]) == (
        "Current Assets", "366880.00", "0.00")
    stock_group, debtors = current["children"]
    stock, = stock_group["ledgers"]
    assert (stock["amount"], stock["source"]) == ("112000.00", "stock_items")
    assert (debtors["name"], debtors["amount"], debtors["party_total"]) == (
        "Sundry Debtors", "254880.00", "254880.00")
    assert (moved["name"], moved["moved"], moved["amount"]) == (
        "Duties & Taxes", True, "34200.00")


def test_defaults_to_the_current_year_and_today(a):
    for path in PATHS:
        body = _ok(a.client, path)
        assert body["fy_id"] == a.fy
        end = body["as_of"] if path == "balance-sheet" else body["to"]
        assert "2026-04-01" <= end <= FY_END


def test_unknown_or_foreign_year_is_404(a):
    org = str(a.org)
    r = a.client.post(f"/api/v1/orgs/{org}/companies",
                      json={"name": "Co B", "gstin": GSTIN_A})
    assert r.status_code == 201, r.text        # active company is now B
    for path in PATHS:
        answers = [_get(a.client, path, fy_id=x)
                   for x in (a.fy, "not-a-uuid", str(uuid.uuid4()))]
        assert [x.status_code for x in answers] == [404, 404, 404], path
        assert {x.text for x in answers} == {
            '{"detail":"Financial year not found"}'}
    # RLS: company B sees none of A's vouchers, whatever it searches for
    for params in ({}, {"q": "acme"},
                   {"from": "2026-04-01", "to": FY_END}):
        book = _ok(a.client, "day-book", **params)
        assert (book["count"], book["total"], book["vouchers"]) == (
            0, "0.00", [])
    assert _ok(a.client, "balance-sheet")["assets"]["groups"] == []


@pytest.mark.parametrize("path,params,message", [
    ("day-book", {"from": "2026-03-31"}, "from must lie in"),
    ("day-book", {"from": "2026-05-02", "to": "2026-05-01"},
     "from must not be after to"),
    ("day-book", {"to": "2026-02-30"}, "to must be a date"),
    ("day-book", {"page_size": 501}, None),
    ("day-book", {"page_size": 0}, None),
    ("day-book", {"page": 0}, None),
    ("day-book", {"page": 10 ** 30}, "page is out of range"),
    ("day-book", {"q": "z" * 101}, "q must be at most 100 characters"),
    ("profit-and-loss", {"to": "2027-04-01"}, "to must lie in"),
    ("profit-and-loss", {"from": "2026-05-02", "to": "2026-05-01"},
     "from must not be after to"),
    ("profit-and-loss", {"from": "2026-02-30"}, "from must be a date"),
    ("balance-sheet", {"as_of": "2027-04-01"}, "as_of must lie in"),
    ("balance-sheet", {"as_of": "2026-02-30"}, "as_of must be a date"),
])
def test_bad_input_is_422(a, path, params, message):
    r = _get(a.client, path, **params)
    assert r.status_code == 422, r.text
    if message:
        assert message in r.json()["detail"]
    assert "zzzz" not in r.text                 # q is never echoed


def _worker(client, org, company, role, n):
    client_admin = _new_client(client)
    _signin(client_admin, "admin", "admin@x.com")
    r = client_admin.post(f"/api/v1/orgs/{org}/invitations", json={
        "email": f"w{n}@x.com",
        "grants": [{"company_id": company, "role": role}]})
    assert r.status_code == 201, r.text
    worker = _new_client(client)
    _signin(worker, f"w{n}", f"w{n}@x.com")
    return worker


COMPANY_ROLES = ("ca_professional", "accountant", "business_owner",
                 "finance_manager", "auditor", "data_entry_operator")


def test_every_company_role_may_read(a):
    # org_admin is the fixture's own session; every role holds reports:read
    assert all(authz.REPORTS_READ in p for p in authz.ROLE_PERMISSIONS.values())
    for n, role in enumerate(COMPANY_ROLES):
        worker = _worker(a.client, str(a.org), str(a.co), role, n)
        for path in PATHS:
            _ok(worker, path)


def test_without_reports_read_is_403(a, monkeypatch):
    # No seeded role lacks reports:read (the plan's "bookkeeper" is only the
    # base permission set in authz), so give one role exactly that set.
    monkeypatch.setitem(authz.ROLE_PERMISSIONS, "auditor", authz._BOOKKEEPER)
    worker = _worker(a.client, str(a.org), str(a.co), "auditor", 9)
    for path in PATHS:
        r = _get(worker, path)
        assert r.status_code == 403, r.text
        assert r.json()["detail"] == "Insufficient permissions"


def test_signed_out_is_401(a):
    anon = _new_client(a.client)
    for path in PATHS:
        assert _get(anon, path).status_code == 401


def test_corrupt_journal_is_500_and_logs_the_company_only(a, engine, caplog):
    with Session(engine) as s, s.begin():
        set_rls_context(s, a.org, a.co)
        # a lone debit: only possible by writing past the posting engine
        s.execute(text(
            "INSERT INTO ledger_entries (id, org_id, company_id, fy_id, "
            "voucher_id, ledger_id, line_no, entry_date, debit, credit) "
            "SELECT gen_random_uuid(), org_id, company_id, fy_id, voucher_id, "
            "ledger_id, 99, entry_date, 1, 0 FROM ledger_entries "
            "ORDER BY entry_date LIMIT 1"))
    logger = logging.getLogger("app.api.reports")
    logger.disabled = False                    # alembic's logging config
    with caplog.at_level(logging.ERROR, logger="app.api.reports"):
        for path in ("profit-and-loss", "balance-sheet"):
            r = _get(a.client, path, fy_id=a.fy, **({} if path !=
                     "balance-sheet" else {"as_of": FY_END}))
            assert r.status_code == 500, r.text
            assert "don't balance" in r.json()["detail"]
    mine = [x.getMessage() for x in caplog.records
            if x.name == "app.api.reports"]
    assert mine == [f"report integrity error for company {a.co}"] * 2
