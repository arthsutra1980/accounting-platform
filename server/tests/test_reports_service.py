"""Plan 0014 step 1.3 — the report services over the real journal."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import event

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput as L
from app.services import fy_dates, reports

from _reports_fixtures import FixtureA, cancel, reverse, services
from test_stock_posting import _B

FY_END = "2027-03-31"


@pytest.fixture()
def a(client):
    return FixtureA(client)


def _day_book(engine, a, **kw):
    with services(engine, a.org, a.co, a.fy) as (ports, fy):
        kw.setdefault("date_to", FY_END)
        return reports.day_book(entry_repo=ports.entry_repo, fy=fy, **kw)


def _pnl(engine, a, date_from=None, date_to=FY_END):
    with services(engine, a.org, a.co, a.fy) as (ports, fy):
        return reports.profit_and_loss(
            ports=ports, company_id=a.co, fy=fy, date_from=date_from,
            date_to=date_to)


def _sheet(engine, a, as_of=FY_END):
    with services(engine, a.org, a.co, a.fy) as (ports, fy):
        return reports.balance_sheet(ports=ports, company_id=a.co, fy=fy,
                                     as_of=as_of)


def _figures(p):
    s = p.statement
    return tuple(str(x) for x in (
        s.revenue.total, s.opening_stock, s.purchases.total, s.closing_stock,
        s.cogs, s.gross_profit, s.net_profit))


def _flat(side):
    out = []
    for g in side.groups:
        out.append((g.name, g.moved, str(g.amount), str(g.party_total)))
        out += [("-", x.name, str(x.amount), x.source) for x in g.ledgers]
        for c in g.children:
            out.append((" " + c.name, c.moved, str(c.amount),
                        str(c.party_total)))
            out += [("-", x.name, str(x.amount), x.source) for x in c.ledgers]
    return out


def test_fixture_a_day_book(engine, a):
    book = _day_book(engine, a)
    assert (book.count, str(book.total), book.page, book.page_size,
            book.include_cancelled, book.q) == (5, "993880.00", 1, 100, True,
                                                None)
    assert [(v.number, str(v.amount), v.role, v.party, v.parties)
            for v in book.vouchers] == [
        ("OB0001", "90000.00", "normal", None, 0),
        ("P0001", "224200.00", "normal", "Bharat Components", 1),
        ("S0001", "254880.00", "normal", "Acme Traders", 1),
        ("S0002", "212400.00", "cancelled", "Acme Traders", 1),
        ("S0003", "212400.00", "cancel_contra", "Acme Traders", 1)]
    s2, s3 = book.vouchers[3:]
    assert s2.cancelled_by == s3.id and s3.cancelled_by is None
    assert (s3.type_code, s3.type_name, s3.date) == ("SALES", "Sales",
                                                    dt.date(2026, 11, 15))
    # D4d: the whole-FY total is the journal's total debit
    with services(engine, a.org, a.co, a.fy) as (ports, fy):
        journal = sum(b.debit_total
                      for b in ports.entry_repo.ledger_balances(fy.id))
    assert book.total == journal

    shown = _day_book(engine, a, include_cancelled=False)
    assert [v.number for v in shown.vouchers] == ["OB0001", "P0001", "S0001"]
    assert (shown.count, str(shown.total)) == (3, "569080.00")

    found = _day_book(engine, a, q="  acme ")
    assert [v.number for v in found.vouchers] == ["S0001", "S0002", "S0003"]
    assert (found.q, found.count, str(found.total)) == ("acme", 3, "679680.00")
    for literal in ("%", "_", "\\", "ac%me"):
        none = _day_book(engine, a, q=literal)
        assert (none.count, str(none.total), none.vouchers) == (0, "0.00", [])
    # number and type name match too
    assert [v.number for v in _day_book(engine, a, q="p000").vouchers] == [
        "P0001"]
    assert _day_book(engine, a, q="purchase").count == 1
    assert _day_book(engine, a, q="   ").count == 5


def test_day_book_pages_and_range(engine, a):
    second = _day_book(engine, a, page=2, page_size=2)
    assert [v.number for v in second.vouchers] == ["S0001", "S0002"]
    assert (second.count, str(second.total)) == (5, "993880.00")
    assert _day_book(engine, a, page=9).vouchers == []
    ranged = _day_book(engine, a, date_from="2026-11-05",
                       date_to="2026-11-10")
    assert [v.number for v in ranged.vouchers] == ["P0001", "S0001"]
    for bad in ({"page": 0}, {"page_size": 501}, {"page": 10 ** 30},
                {"q": "a\x00b"}, {"date_from": "2026-02-30"}):
        with pytest.raises(fy_dates.QueryInputError):
            _day_book(engine, a, **bad)


def test_search_matches_wildcard_characters_literally(engine, a):
    r = a.client.post(f"/api/v1/vouchers/{a.s1['id']}/cancel", json={
        "reason": "x", "narration": "100% off_sale \\ done"})
    assert r.status_code == 200, r.text
    for literal in ("%", "_", "\\", "100% off_", "OFF_SALE"):
        assert [v.number for v in _day_book(engine, a, q=literal).vouchers
                ] == ["S0004"], literal


def test_fixture_a_profit_and_loss_and_monthly_split(engine, a):
    full = _pnl(engine, a)
    assert _figures(full) == ("216000.00", "90000.00", "190000.00",
                              "112000.00", "168000.00", "48000.00",
                              "48000.00")
    s = full.statement
    assert (str(s.gross_margin_pct), str(s.net_margin_pct)) == ("22.22",
                                                                "22.22")
    assert [(x.name, str(x.amount)) for x in s.revenue.ledgers] == [
        ("Sales GST 18%", "216000.00")]
    assert (full.stock_tracking, full.stock_not_counted) == (True, [])
    assert _figures(_pnl(engine, a, date_to="2026-10-31")) == (
        "0.00", "90000.00", "0.00", "90000.00", "0.00", "0.00", "0.00")
    assert _figures(_pnl(engine, a, date_from="2026-11-01")) == (
        "216000.00", "90000.00", "190000.00", "112000.00", "168000.00",
        "48000.00", "48000.00")
    # mid-FY opening stock = the closing stock of the day before
    mid = _pnl(engine, a, date_from="2026-11-10")
    assert (str(mid.statement.opening_stock),
            str(mid.statement.purchases.total),
            str(mid.statement.net_profit)) == ("280000.00", "0.00",
                                               "48000.00")


def test_fixture_a_balance_sheet(engine, a):
    report = _sheet(engine, a)
    b = report.sheet
    assert _flat(b.assets) == [
        ("Current Assets", False, "366880.00", "0.00"),
        (" Stock-in-Hand", False, "112000.00", "0.00"),
        ("-", "Stock-in-Hand", "112000.00", "stock_items"),
        (" Sundry Debtors", False, "254880.00", "254880.00"),
        ("-", "Acme Traders", "254880.00", "journal"),
        ("Duties & Taxes", True, "34200.00", "0.00"),
        ("-", "Input CGST", "17100.00", "journal"),
        ("-", "Input SGST", "17100.00", "journal")]
    assert _flat(b.liabilities) == [
        ("Current Liabilities", False, "263080.00", "0.00"),
        (" Duties & Taxes", False, "38880.00", "0.00"),
        ("-", "Output CGST", "19440.00", "journal"),
        ("-", "Output SGST", "19440.00", "journal"),
        (" Sundry Creditors", False, "224200.00", "224200.00"),
        ("-", "Bharat Components", "224200.00", "journal")]
    assert _flat(b.equity) == [
        ("Capital Account", False, "90000.00", "0.00"),
        ("-", "Opening Balance Difference", "90000.00", "journal")]
    assert (str(b.assets.total), str(b.equity_and_liabilities_total),
            str(b.current_profit), str(b.closing_stock),
            str(b.opening_difference), b.balanced) == (
        "401080.00", "401080.00", "48000.00", "112000.00", "90000.00", True)
    start = _sheet(engine, a, as_of="2026-04-01").sheet
    assert (str(start.assets.total), str(start.current_profit),
            start.balanced) == ("90000.00", "0.00", True)


def test_after_cancelling_s0001(engine, a):
    cancel(a.client, a.s1["id"])
    p = _pnl(engine, a)
    assert _figures(p) == ("0.00", "90000.00", "190000.00", "280000.00",
                           "0.00", "0.00", "0.00")
    assert (p.statement.gross_margin_pct, p.statement.net_margin_pct) == (None,
                                                                          None)
    b = _sheet(engine, a).sheet
    assert (str(b.assets.total), str(b.liabilities.total),
            str(b.equity.total), b.balanced) == ("314200.00", "224200.00",
                                                 "90000.00", True)
    assert "Acme Traders" not in [row[1] for row in _flat(b.assets)]


def test_reversal_is_a_dated_entry(engine, a):
    reverse(a.client, a.p1["id"], "2026-12-03")
    december = _pnl(engine, a, date_from="2026-12-01", date_to="2026-12-31")
    assert str(december.statement.purchases.total) == "-190000.00"
    assert str(_pnl(engine, a, date_from="2026-11-01", date_to="2026-11-30"
                    ).statement.purchases.total) == "190000.00"
    book = _day_book(engine, a, include_cancelled=False)
    rows = {v.number: v for v in book.vouchers}
    assert (rows["P0001"].role, rows["P0002"].role) == ("normal", "reversal")
    assert rows["P0001"].reversed_by == rows["P0002"].id
    assert rows["P0002"].reverses == rows["P0001"].id


def test_item_below_zero_is_reported_and_stock_off(engine, a):
    r = a.client.post("/api/v1/stock-items",
                      json={"name": "Cable", "gst_rate": "18"})
    cable = r.json()["item"]["id"]
    a.trade("sales", "2026-11-20", "5", "100", item=cable)
    r = a.client.patch("/api/v1/company", json={"stock_enabled": False})
    assert r.status_code == 200, r.text
    for report in (_pnl(engine, a), _sheet(engine, a)):
        assert report.stock_tracking is False
        assert [(x.name, x.close_qty) for x in report.stock_not_counted] == [
            ("Cable", D("-5"))]
    # the below-zero item counts 0; it is not netted against the monitor
    assert str(_pnl(engine, a).statement.closing_stock) == "112000.00"
    assert _sheet(engine, a).sheet.balanced


# --- statement counts -----------------------------------------------------------------
class _Many(_B):
    """Journal vouchers over any number of expense ledgers, plus one item that
    is below zero (so every optional statement runs)."""

    def __init__(self, db, set_tenant):
        super().__init__(db, set_tenant)
        self.extra = []
        self.post(self.sale())

    def grow(self, ledgers, vouchers):
        group = self.groups.find_by_name(self.co, coa.GRP_INDIRECT_EXPENSES)
        led = repo.SqlLedgerRepo(self.db)
        while len(self.extra) < ledgers:
            self.extra.append(led.create(
                org_id=self.org, company_id=self.co,
                account_group_id=group.id,
                name=f"Expense {len(self.extra)}").id)
        have = len(repo.SqlVoucherRepo(self.db).list_for_company(self.co))
        for i in range(have, vouchers):
            self.post(self.draft("JOURNAL", [
                L(ledger_id=self.extra[i % len(self.extra)], debit=D("10")),
                L(ledger_id=self.led["CAPITAL"], credit=D("10"))],
                date=dt.date(2026, 6, 1)))

    def counts(self, engine):
        self.db.flush()
        ports = reports.ReportPorts(
            entry_repo=repo.SqlLedgerEntryRepo(self.db),
            ledger_repo=repo.SqlLedgerRepo(self.db), group_repo=self.groups,
            stock_repo=self.stock, company_repo=repo.SqlCompanyRepo(self.db))
        common = dict(ports=ports, company_id=self.co, fy=self.fy)
        runs = {
            "day_book": lambda: reports.day_book(
                entry_repo=ports.entry_repo, fy=self.fy, date_to=FY_END,
                q="journal"),
            "pnl": lambda: reports.profit_and_loss(
                date_from="2026-05-01", date_to=FY_END, **common),
            "sheet": lambda: reports.balance_sheet(as_of=FY_END, **common)}
        out = {}
        for name, run in runs.items():
            self.db.expunge_all()          # nothing served from the session
            seen = []

            def count(conn, cursor, statement, *args):
                seen.append(statement)
            event.listen(engine, "before_cursor_execute", count)
            try:
                result = run()
            finally:
                event.remove(engine, "before_cursor_execute", count)
            out[name] = (len(seen), result)
        return out


def test_statement_count_does_not_grow(db, set_tenant, engine):
    books = _Many(db, set_tenant)
    books.grow(2, 3)
    small = books.counts(engine)
    books.grow(20, 30)
    large = books.counts(engine)
    assert large["day_book"][1].count > small["day_book"][1].count
    assert len(large["pnl"][1].statement.indirect_expenses.ledgers) == 20
    assert large["sheet"][1].sheet.balanced
    for name, expected in (("day_book", 2), ("pnl", 8), ("sheet", 6)):
        assert (small[name][0], large[name][0]) == (expected, expected), name
