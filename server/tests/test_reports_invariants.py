"""Plan 0014 step 1.5 — the report invariants (D4 a–d) over Fixtures A and B,
and the plan's "Also tested" cases."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from app.adapters.persistence import repositories as repo
from app.domain import coa

from _reports_fixtures import (FixtureA, FixtureB, entry, report,
                               services)
from test_accounting_api import _create_fy, _journal_type, _org_company

START, END = "2026-04-01", "2027-03-31"
DATES = (START, "2026-10-31", "2026-11-22", "2026-12-31", END)
PNL_SUMS = ("revenue", "direct_incomes", "purchases", "direct_expenses",
            "other_incomes", "indirect_expenses")


@pytest.fixture(params=["A", "B"])
def books(request, client):
    return (FixtureA if request.param == "A" else FixtureB)(client)


def _pnl(books, date_from=START, date_to=END, fy=None):
    return report(books.client, "profit-and-loss", fy_id=fy or books.fy,
                  **{"from": date_from, "to": date_to})


def _sheet(books, as_of=END, fy=None):
    return report(books.client, "balance-sheet", fy_id=fy or books.fy,
                  as_of=as_of)


def _book(books, fy=None, **params):
    params.setdefault("to", END)
    return report(books.client, "day-book", fy_id=fy or books.fy, **params)


def _ledgers(side):
    """``{ledger name: (group name, moved, amount, source)}`` of one side."""
    out = {}

    def walk(group):
        for x in group["ledgers"]:
            out[x["name"]] = (group["name"], group["moved"], x["amount"],
                              x["source"])
        for child in group["children"]:
            walk(child)
    for g in side["groups"]:
        walk(g)
    return out


def _balanced(sheet):
    assert sheet["balanced"] is True and sheet["difference"] == "0.00"
    assert sheet["assets"]["total"] == sheet["equity_and_liabilities_total"]
    assert D(sheet["equity_and_liabilities_total"]) == (
        D(sheet["liabilities"]["total"]) + D(sheet["equity"]["total"])
        + D(sheet["current_profit"]))


def _retained(engine, books, fy_id):
    """Retained Earnings' balance at the end of ``fy_id`` (credit positive)."""
    with services(engine, books.org, books.co, fy_id) as (ports, fy):
        led = ports.ledger_repo.find_by_code(books.co,
                                             coa.CODE_RETAINED_EARNINGS)
        return -sum((b.net for b in ports.entry_repo.ledger_balances(fy.id)
                     if b.ledger_id == led.id), D("0.00"))


def _next_year(client, start_year):
    r = client.post("/api/v1/financial-years", json={
        "start_date": f"{start_year}-04-01",
        "end_date": f"{start_year + 1}-03-31",
        "label": f"{start_year}-{str(start_year + 1)[2:]}"})
    assert r.status_code == 201, r.text
    return r.json()["financial_year"]["id"]


def _close(client, prior, new):
    r = client.post(f"/api/v1/financial-years/{prior}/close",
                    json={"new_fy_id": new})
    assert r.status_code == 200, r.text


# --- D4 --------------------------------------------------------------------------------
def test_a_full_year_profit_is_what_close_credits(books, engine):
    before = _retained(engine, books, books.fy)
    profit = _pnl(books)["net_profit"]
    fy2 = _next_year(books.client, 2027)
    _close(books.client, books.fy, fy2)
    assert _retained(engine, books, fy2) - before == D(profit) != 0


def test_a_holds_from_the_second_year_to_the_third(client, engine):
    books = FixtureA(client)
    fy2 = _next_year(client, 2027)
    _close(client, books.fy, fy2)
    for kind, party, day, qty, rate in (
            ("purchase", books.supplier, "2027-05-01", "5", "10000"),
            ("sales", books.acme, "2027-06-01", "10", "12000")):
        entry(client, {"type": kind, "fy_id": fy2, "date": day,
                       "party_ledger_id": party, "items": [
                           {"stock_item_id": books.item, "qty": qty,
                            "rate": rate}]})
    p = _pnl(books, "2027-04-01", "2028-03-31", fy=fy2)
    # 12 @ 112000 carried + 5 @ 50000; 7 left = 66705.88
    assert (p["opening_stock"], p["closing_stock"], p["net_profit"]) == (
        "112000.00", "66705.88", "24705.88")
    at_end = _retained(engine, books, fy2)
    assert at_end == D("48000.00")
    fy3 = _next_year(client, 2028)
    _close(client, fy2, fy3)
    assert _retained(engine, books, fy3) - at_end == D("24705.88")


@pytest.mark.parametrize("as_of", DATES)
def test_b_and_c_balance_and_stock_at_each_date(books, as_of):
    sheet = _sheet(books, as_of)
    _balanced(sheet)
    r = books.client.get("/api/v1/stock-items",
                         params={"fy_id": books.fy, "as_of": as_of})
    s1 = r.json()["stock"]
    assert sheet["closing_stock"] == s1["totals"]["close_value"]
    assert sorted(x["name"] for x in sheet["stock_not_counted"]) == sorted(
        x["name"] for x in s1["items"] if x["status"] == "negative")


def test_d_day_book_total_is_the_journal_debit(books, engine):
    total = _book(books)["total"]
    with services(engine, books.org, books.co, books.fy) as (ports, fy):
        debit = sum(b.debit_total
                    for b in ports.entry_repo.ledger_balances(fy.id))
    assert D(total) == debit > 0


def test_monthly_profit_and_loss_adds_up_to_the_year(books):
    months = []
    for i in range(12):
        year, month = (2026, 4 + i) if i < 9 else (2027, i - 8)
        first = dt.date(year, month, 1)
        following = dt.date(year + month // 12, month % 12 + 1, 1)
        months.append(_pnl(books, first.isoformat(),
                           (following - dt.timedelta(days=1)).isoformat()))
    year_ = _pnl(books)
    for key in PNL_SUMS:
        assert sum(D(m[key]["total"]) for m in months) == D(year_[key]["total"])
    for key in ("cogs", "gross_profit", "net_profit"):
        assert sum(D(m[key]) for m in months) == D(year_[key]), key
    assert months[0]["opening_stock"] == year_["opening_stock"] == "90000.00"
    assert months[-1]["closing_stock"] == year_["closing_stock"]
    for earlier, later in zip(months, months[1:]):
        assert earlier["closing_stock"] == later["opening_stock"]
    # the current profit of the sheet is the P&L from the FY start
    for as_of in DATES:
        assert _sheet(books, as_of)["current_profit"] == _pnl(
            books, START, as_of)["net_profit"]


# --- Fixture B -----------------------------------------------------------------------------
@pytest.fixture()
def b(client):
    return FixtureB(client)


def test_cash_rent_and_round_off(b):
    p = _pnl(b)
    assert [(x["name"], x["amount"])
            for x in p["indirect_expenses"]["ledgers"]] == [
        ("Rent", "5000.00"), ("Round Off", "-0.01")]
    assert p["indirect_expenses"]["total"] == "4999.99"
    assert _ledgers(_sheet(b)["assets"])["Cash"] == (
        "Cash-in-Hand", False, "97000.00", "journal")  # 100000 − 5000 + 2000


def test_reversal(b):
    december = _pnl(b, "2026-12-01", "2026-12-31")
    assert december["purchases"]["total"] == "-190000.00"
    assert _pnl(b, "2026-11-01", "2026-11-30")["purchases"]["total"] == (
        "190800.00")                           # P0001 + the 25-Nov cable buy
    # November as reported before the reversal still holds, cable apart
    before = b.november_before_reversal
    assert before["purchases"]["total"] == "190000.00"
    assert before["closing_stock"] == "112000.00"
    rows = {v["number"]: v
            for v in _book(b, include_cancelled="false")["vouchers"]}
    assert (rows["P0001"]["role"], rows["P0002"]["role"]) == ("normal",
                                                             "reversal")
    assert rows["P0001"]["reversed_by"] == rows["P0002"]["id"]
    assert rows["P0002"]["reverses"] == rows["P0001"]["id"]
    assert rows["P0002"]["date"] == "2026-12-03"


def test_november_is_unchanged_by_a_later_reversal(client):
    books = FixtureA(client)
    before = _pnl(books, "2026-11-01", "2026-11-30")
    r = client.post(f"/api/v1/vouchers/{books.p1['id']}/reverse",
                    json={"reversal_date": "2026-12-03", "reason": "x"})
    assert r.status_code == 200, r.text
    assert _pnl(books, "2026-11-01", "2026-11-30") == before


def test_item_below_zero_mid_year(b):
    sheet = _sheet(b, "2026-11-22")
    assert [(x["name"], x["close_qty"])
            for x in sheet["stock_not_counted"]] == [("Cable", "-5.000")]
    assert sheet["closing_stock"] == "112000.00"      # the monitor alone
    _balanced(sheet)
    p = _pnl(b, START, "2026-11-22")
    assert [x["name"] for x in p["stock_not_counted"]] == ["Cable"]
    assert _sheet(b, "2026-11-25")["closing_stock"] == "112400.00"


def test_overdraft_and_customer_advance_are_liabilities(b):
    sheet = _sheet(b)
    liabilities = _ledgers(sheet["liabilities"])
    assert liabilities["HDFC Current"] == ("Bank Accounts", True, "10000.00",
                                           "journal")
    assert liabilities["Zed Retail"] == ("Sundry Debtors", True, "2000.00",
                                         "journal")
    assert not {"HDFC Current", "Zed Retail"} & set(_ledgers(sheet["assets"]))
    advance, = [g for g in sheet["liabilities"]["groups"]
                if g["name"] == "Sundry Debtors"]
    assert advance["party_total"] == "2000.00"
    _balanced(sheet)


# --- Also tested ---------------------------------------------------------------------------
def test_empty_year(client):
    _org_company(client)
    fy = _create_fy(client)
    p = report(client, "profit-and-loss", fy_id=fy, to=END)
    for key in PNL_SUMS:
        assert p[key] == {"total": "0.00", "ledgers": []}
    for key in ("opening_stock", "closing_stock", "cogs", "gross_profit",
                "net_profit"):
        assert p[key] == "0.00", key
    assert p["gross_margin_pct"] is None and p["net_margin_pct"] is None
    sheet = report(client, "balance-sheet", fy_id=fy, as_of=END)
    _balanced(sheet)
    assert sheet["assets"] == sheet["liabilities"] == sheet["equity"] == {
        "total": "0.00", "groups": []}
    book = report(client, "day-book", fy_id=fy, to=END)
    assert (book["count"], book["total"], book["vouchers"]) == (0, "0.00", [])


def test_a_moved_ledger_and_an_unknown_income_root(b, engine):
    before = _pnl(b)
    with services(engine, b.org, b.co, b.fy) as (ports, _fy):
        direct = ports.group_repo.find_by_name(b.co, coa.GRP_DIRECT_EXPENSES)
        royalty_group = ports.group_repo.create(
            org_id=b.org, company_id=b.co, name="Royalty Income",
            nature="income")
        royalty = ports.ledger_repo.create(
            org_id=b.org, company_id=b.co,
            account_group_id=royalty_group.id, name="Royalties")
        ports.ledger_repo.update(b.rent, account_group_id=direct.id)
    r = b.client.post("/api/v1/vouchers", json={
        "fy_id": b.fy, "voucher_type_id": _journal_type(b.client),
        "date": "2026-12-10", "lines": [
            {"ledger_id": b.cash, "debit": "700.00"},
            {"ledger_id": str(royalty.id), "credit": "700.00"}]})
    assert r.status_code == 201, r.text
    r = b.client.post(f"/api/v1/vouchers/{r.json()['voucher']['id']}/post")
    assert r.status_code == 200, r.text
    after = _pnl(b)
    assert [x["name"] for x in after["direct_expenses"]["ledgers"]] == ["Rent"]
    assert "Rent" not in [x["name"]
                          for x in after["indirect_expenses"]["ledgers"]]
    assert [(x["name"], x["amount"])
            for x in after["other_incomes"]["ledgers"]] == [
        ("Royalties", "700.00")]
    assert D(after["gross_profit"]) == D(before["gross_profit"]) - 5000
    assert D(after["net_profit"]) == D(before["net_profit"]) + 700
    _balanced(_sheet(b))


def test_a_regenerated_opening_voucher(client):
    books = FixtureA(client)
    rows = client.get("/api/v1/ledgers").json()["ledgers"]
    ids = {x["code"]: x["id"] for x in rows if x["code"]}
    r = client.put(f"/api/v1/financial-years/{books.fy}/opening-balances",
                   json={"lines": [
                       {"ledger_id": ids["CASH"], "debit": "1000.00"},
                       {"ledger_id": ids["CAPITAL"], "credit": "1000.00"}]})
    assert r.status_code == 200, r.text
    openings = [v for v in _book(books)["vouchers"]
                if v["type_code"] == "OPENING_BALANCE"]
    # the cancellation contra takes a number of its own, so the live opening
    # is the third one
    assert [(v["number"], v["role"], v["amount"]) for v in openings] == [
        ("OB0001", "cancelled", "90000.00"),
        ("OB0002", "cancel_contra", "90000.00"),
        ("OB0003", "normal", "91000.00")]
    assert openings[0]["cancelled_by"] == openings[1]["id"]
    assert _pnl(books)["opening_stock"] == "90000.00"
    sheet = _sheet(books)
    _balanced(sheet)
    assert sheet["assets"]["total"] == "402080.00"     # 401080 + the cash
    assert sheet["equity"]["total"] == "91000.00"


def test_a_closed_year_reads_the_same(b):
    def snapshot():
        return (_book(b), _pnl(b), _sheet(b), _sheet(b, "2026-11-22"))
    before = snapshot()
    _close(b.client, b.fy, _next_year(b.client, 2027))
    assert snapshot() == before


def test_the_second_year_opens_with_retained_earnings(client):
    books = FixtureA(client)
    fy2 = _next_year(client, 2027)
    _close(client, books.fy, fy2)
    sheet = _sheet(books, "2027-04-01", fy=fy2)
    _balanced(sheet)
    assert _ledgers(sheet["equity"])["Retained Earnings"][2] == "48000.00"
    assert sheet["current_profit"] == "0.00"
    assert sheet["closing_stock"] == "112000.00"
    assert sheet["assets"]["total"] == "401080.00"


def test_stock_tracking_off_changes_only_the_flag(client):
    books = FixtureA(client)
    on = _pnl(books)
    r = client.patch("/api/v1/company", json={"stock_enabled": False})
    assert r.status_code == 200, r.text
    assert _pnl(books) == {**on, "stock_tracking": False}
