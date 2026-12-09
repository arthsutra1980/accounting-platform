"""Plan 0014 step 1.6 — contract lock for R1–R3 (contract_version 1, frozen):
key sets, enums, wire formats and error strings."""
from __future__ import annotations

import re
import uuid

import pytest

from _reports_fixtures import FixtureB, report

MONEY = re.compile(r"^(?!-0\.00$)-?\d+\.\d{2}$")
QTY = re.compile(r"^-?\d+\.\d{3}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ROLES = {"normal", "cancelled", "cancel_contra", "reversal"}

R1 = {"fy_id", "from", "to", "q", "include_cancelled", "page", "page_size",
      "count", "total", "vouchers"}
R1_VOUCHER = {"id", "number", "date", "type_code", "type_name", "status",
              "role", "party", "parties", "narration", "amount",
              "reversed_by", "reverses", "cancelled_by",
              "invoice_no", "party_gstin"}      # plan 0018 A-C5
SECTIONS = ("revenue", "direct_incomes", "purchases", "direct_expenses",
            "other_incomes", "indirect_expenses")
R2_MONEY = ("opening_stock", "closing_stock", "cogs", "gross_profit",
            "net_profit")
R2 = {"fy_id", "from", "to", *SECTIONS, *R2_MONEY, "gross_margin_pct",
      "net_margin_pct", "stock_tracking", "stock_not_counted"}
R2_LEDGER = {"ledger_id", "name", "code", "amount"}
R3_MONEY = ("current_profit", "closing_stock", "equity_and_liabilities_total",
            "difference", "opening_difference")
R3 = {"fy_id", "as_of", "assets", "liabilities", "equity", *R3_MONEY,
      "balanced", "stock_tracking", "stock_not_counted"}
GROUP = {"group_id", "name", "moved", "amount", "party_total", "ledgers",
         "children"}
GROUP_LEDGER = {"ledger_id", "name", "code", "amount", "is_party", "source"}
NOT_COUNTED = {"stock_item_id", "name", "close_qty"}


@pytest.fixture()
def b(client):
    return FixtureB(client)


def _money(*values):
    for v in values:
        assert isinstance(v, str) and MONEY.match(v), v


def _uuid(value):
    assert str(uuid.UUID(value)) == value


def _not_counted(rows):
    assert rows
    for x in rows:
        assert set(x) == NOT_COUNTED and QTY.match(x["close_qty"])
        _uuid(x["stock_item_id"])


def test_r1_shape(b):
    r = b.client.get("/api/v1/reports/day-book",
                     params={"fy_id": b.fy, "to": "2027-03-31"})
    assert set(r.json()) == {"day_book"}
    book = r.json()["day_book"]
    assert set(book) == R1
    _money(book["total"])
    assert DAY.match(book["from"]) and DAY.match(book["to"])
    assert all(type(book[k]) is int for k in ("page", "page_size", "count"))
    for v in book["vouchers"]:
        assert set(v) == R1_VOUCHER
        assert v["role"] in ROLES
        assert v["status"] in {"posted", "cancelled"}
        assert DAY.match(v["date"]) and type(v["parties"]) is int
        assert (v["party"] is not None) == (v["parties"] == 1)
        _money(v["amount"])
        _uuid(v["id"])
        for key in ("reversed_by", "reverses", "cancelled_by"):
            if v[key] is not None:
                _uuid(v[key])
    assert {v["role"] for v in book["vouchers"]} == ROLES


def test_r2_shape(b):
    p = report(b.client, "profit-and-loss", fy_id=b.fy, to="2027-03-31")
    assert set(p) == R2
    _money(*(p[k] for k in R2_MONEY), p["gross_margin_pct"],
           p["net_margin_pct"])
    for key in SECTIONS:
        assert set(p[key]) == {"total", "ledgers"}
        _money(p[key]["total"])
        for x in p[key]["ledgers"]:
            assert set(x) == R2_LEDGER
            _money(x["amount"])
            _uuid(x["ledger_id"])
        names = [x["name"].casefold() for x in p[key]["ledgers"]]
        assert names == sorted(names)
    assert type(p["stock_tracking"]) is bool
    _not_counted(p["stock_not_counted"])


def test_r3_shape(b):
    s = report(b.client, "balance-sheet", fy_id=b.fy, as_of="2027-03-31")
    assert set(s) == R3
    _money(*(s[k] for k in R3_MONEY))
    assert s["balanced"] is True and type(s["stock_tracking"]) is bool
    _not_counted(s["stock_not_counted"])
    sources, moved = set(), set()

    def group(g, depth):
        assert set(g) == GROUP and depth <= 1
        _money(g["amount"], g["party_total"])
        _uuid(g["group_id"])
        moved.add(g["moved"])
        for x in g["ledgers"]:
            assert set(x) == GROUP_LEDGER and type(x["is_party"]) is bool
            _money(x["amount"])
            assert x["amount"] != "0.00"
            _uuid(x["ledger_id"])
            sources.add(x["source"])
        for child in g["children"]:
            group(child, depth + 1)
    for side in ("assets", "liabilities", "equity"):
        assert set(s[side]) == {"total", "groups"}
        _money(s[side]["total"])
        for g in s[side]["groups"]:
            group(g, 0)
    assert sources == {"journal", "stock_items"} and moved == {True, False}


@pytest.mark.parametrize("path,params,status,detail", [
    ("day-book", {"fy_id": "nope"}, 404, "Financial year not found"),
    ("profit-and-loss", {"fy_id": str(uuid.uuid4())}, 404,
     "Financial year not found"),
    ("balance-sheet", {"as_of": "31-03-2027"}, 422,
     "as_of must be a date (YYYY-MM-DD)"),
    ("balance-sheet", {"as_of": "2025-01-01"}, 422,
     "as_of must lie in FY 2026-27 (2026-04-01 to 2027-03-31)"),
    ("profit-and-loss", {"from": "2025-01-01"}, 422,
     "from must lie in FY 2026-27 (2026-04-01 to 2027-03-31)"),
    ("profit-and-loss", {"from": "2026-05-02", "to": "2026-05-01"}, 422,
     "from must not be after to"),
    ("day-book", {"q": "y" * 101}, 422, "q must be at most 100 characters"),
])
def test_error_strings(client, path, params, status, detail):
    from test_accounting_api import _create_fy, _org_company
    _org_company(client)
    _create_fy(client)
    r = client.get(f"/api/v1/reports/{path}", params=params)
    assert (r.status_code, r.json()) == (status, {"detail": detail})


@pytest.mark.parametrize("path", ["day-book", "profit-and-loss",
                                  "balance-sheet"])
def test_no_active_company_and_no_year(client, path):
    from test_accounting_api import _signin
    _signin(client, "admin", "admin@x.com")
    client.post("/api/v1/orgs", json={"name": "Firm"})
    r = client.get(f"/api/v1/reports/{path}")
    assert (r.status_code, r.json()) == (400,
                                         {"detail": "Select a company first"})


def test_company_without_a_financial_year_is_409(client, engine):
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from app.adapters.persistence.db import set_rls_context
    from test_accounting_api import _org_company
    org, company = _org_company(client)
    # since plan 0010 a company is born with its first year: remove it
    with Session(engine) as s, s.begin():
        set_rls_context(s, uuid.UUID(org), uuid.UUID(company))
        s.execute(text("DELETE FROM financial_periods"))
        s.execute(text("DELETE FROM financial_years"))
    for path in ("day-book", "profit-and-loss", "balance-sheet"):
        r = client.get(f"/api/v1/reports/{path}")
        assert (r.status_code, r.json()) == (
            409, {"detail": "This company has no financial year yet"}), path
