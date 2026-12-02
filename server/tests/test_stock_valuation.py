"""Plan 0012 BE3 — stock_valuation / stock_report / stock_movements + the
FIFO-ready lot reconstruction.

Rows are written straight through the repos here (the posting engine that
writes them in production is BE5) so the valuation maths is tested on exact,
hand-placed journals — including a cross-FY reversal row, which the engine
itself cannot produce today (a reversal shares its original's FY).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import event

from app.adapters.persistence import repositories as repo
from app.domain import stock as sd
from app.ports.stock_repo import ItemLineInput, StockEntryInput
from app.ports.voucher_repo import DraftLineInput
from app.services import stock_valuation as sv

from _c3_helpers import (NEXT_END, NEXT_LABEL, NEXT_START, make_fy,
                         seed_masters, two_companies)


class _Books:
    def __init__(self, db, set_tenant):
        self.db = db
        self.org, self.co, _ = two_companies(db)
        set_tenant(self.org, self.co)
        seed_masters(db, self.org, self.co)
        self.fy = make_fy(db, self.org, self.co)
        self.stock = repo.SqlStockRepo(db)
        led = repo.SqlLedgerRepo(db)
        self.cash = led.find_by_code(self.co, "CASH").id
        self.cap = led.find_by_code(self.co, "CAPITAL").id
        self.vt = {c: repo.SqlVoucherTypeRepo(db).find_by_code(self.co, c).id
                   for c in ("PURCHASE", "SALES", "OPENING_BALANCE")}

    def item(self, name="LED Monitor 24in", reorder=None):
        return self.stock.create_item(
            org_id=self.org, company_id=self.co, name=name, unit="NOS",
            hsn_sac="8528", gst_rate=D("18"), reorder_level=reorder,
            created_by=None)

    def move(self, item, kind, qty, value, day, *, fy=None, undo=None):
        """One voucher with one item line + its stock row. ``undo`` = the
        (line_id, entry) being offset → a contra row."""
        fy = fy or self.fy
        code = {"opening": "OPENING_BALANCE", "purchase": "PURCHASE",
                "sales": "SALES"}[kind]
        v = repo.SqlVoucherRepo(self.db).create_draft(
            org_id=self.org, company_id=self.co, fy_id=fy.id,
            voucher_type_id=self.vt[code], date=day,
            lines=[DraftLineInput(ledger_id=self.cash, debit=D("1.00")),
                   DraftLineInput(ledger_id=self.cap, credit=D("1.00"))],
            items=[ItemLineInput(
                stock_item_id=item.id, qty=D(qty), unit="NOS", rate=D("1"),
                value=D(value), is_contra=undo is not None,
                offsets_item_line_id=undo[0] if undo else None)])
        q, val = sd.signed(kind, D(qty), D(value), undo is not None)
        e, = self.stock.add_entries(
            org_id=self.org, company_id=self.co, fy_id=fy.id, voucher_id=v.id,
            entry_date=day, entries=[StockEntryInput(
                voucher_item_line_id=v.items[0].id, stock_item_id=item.id,
                kind=kind, qty=q, value=val,
                offsets_entry_id=undo[1].id if undo else None)])
        return v.items[0].id, e


@pytest.fixture()
def books(db, set_tenant):
    return _Books(db, set_tenant)


def _apr(d):
    return dt.date(2026, 4, d)


def test_wac_from_the_journal(books):
    it = books.item(reorder=D("15"))
    books.move(it, "opening", "10", "90000.00", _apr(1))
    books.move(it, "purchase", "20", "190000.00", _apr(5))
    books.move(it, "sales", "18", "216000.00", dt.date(2026, 5, 2))
    v = sv.stock_valuation(books.stock, books.fy, dt.date(2027, 3, 31))[it.id]
    assert (v.close_qty, v.avg_cost, v.close_value) == (
        D("12.000"), D("9333.3333"), D("112000.00"))
    rep = sv.stock_report(books.stock, books.co, books.fy, dt.date(2027, 3, 31))
    row, = rep["items"]
    assert {k: row[k] for k in ("open_qty", "open_value", "pur_qty",
                                "pur_value", "sold_qty", "close_qty",
                                "avg_cost", "close_value", "status",
                                "gst_rate", "reorder_level")} == {
        "open_qty": "10.000", "open_value": "90000.00", "pur_qty": "20.000",
        "pur_value": "190000.00", "sold_qty": "18.000", "close_qty": "12.000",
        "avg_cost": "9333.3333", "close_value": "112000.00", "status": "low",
        "gst_rate": "18", "reorder_level": "15.000"}
    assert rep["totals"] == {"open_value": "90000.00",
                             "pur_value": "190000.00",
                             "close_value": "112000.00"}
    assert rep["negative_count"] == 0


def test_row_dated_exactly_as_of_is_included(books):
    it = books.item()
    books.move(it, "purchase", "3", "300.00", _apr(10))
    assert it.id not in sv.stock_valuation(books.stock, books.fy, _apr(9))
    assert sv.stock_valuation(books.stock, books.fy,
                              _apr(10))[it.id].close_qty == D("3")


def test_cancelled_purchase_nets_and_lot_disappears(books):
    it = books.item()
    books.move(it, "opening", "10", "90000.00", _apr(1))
    keep = books.move(it, "purchase", "20", "190000.00", _apr(5))
    gone = books.move(it, "purchase", "5", "50000.00", _apr(20))
    books.move(it, "purchase", "5", "50000.00", _apr(20), undo=gone)
    v = sv.stock_valuation(books.stock, books.fy, dt.date(2026, 6, 30))[it.id]
    assert (v.pur_qty, v.pur_value) == (D("20.000"), D("190000.00"))
    # FIFO-ready: the lots rebuild from stock_entries alone
    lots = sd.lots(books.stock.entries_for_item(it.id, books.fy.id))
    assert [(x["date"], x["qty"], x["value"]) for x in lots] == [
        (_apr(1), D("10.000"), D("90000.00")),
        (_apr(5), D("20.000"), D("190000.00"))]
    assert keep[1].id != gone[1].id


def test_reversal_in_a_later_fy_counts_only_there(books):
    it = books.item()
    fy2 = make_fy(books.db, books.org, books.co, start=NEXT_START,
                  end=NEXT_END, label=NEXT_LABEL)
    orig = books.move(it, "purchase", "4", "400.00", _apr(5))
    sale = books.move(it, "sales", "1", "150.00", _apr(6))
    books.move(it, "purchase", "4", "400.00", dt.date(2027, 5, 1), fy=fy2,
               undo=orig)
    books.move(it, "sales", "1", "150.00", dt.date(2027, 5, 1), fy=fy2,
               undo=sale)
    v1 = sv.stock_valuation(books.stock, books.fy, dt.date(2027, 3, 31))[it.id]
    assert (v1.pur_qty, v1.sold_qty, v1.close_qty) == (D("4"), D("1"), D("3"))
    v2 = sv.stock_valuation(books.stock, fy2, NEXT_END)[it.id]
    assert (v2.pur_qty, v2.pur_value, v2.sold_qty) == (D("-4"), D("-400"),
                                                       D("-1"))
    assert v2.avg_cost is None and v2.close_value == D("0.00")


def test_report_is_three_statements_for_200_items(books, engine):
    items = [books.item(name=f"Item {i:03}") for i in range(200)]
    for it in items[:50]:
        books.move(it, "purchase", "1", "10.00", _apr(2))
    books.db.flush()
    seen = []

    def count(conn, cursor, statement, *a):
        seen.append(statement)
    event.listen(engine, "before_cursor_execute", count)
    try:
        rep = sv.stock_report(books.stock, books.co, books.fy, _apr(30))
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(rep["items"]) == 200
    assert len(seen) <= 3, seen
    assert [r["name"] for r in rep["items"]][:2] == ["Item 000", "Item 001"]
    assert rep["items"][0]["can_delete"] is False
    assert rep["items"][199]["can_delete"] is True


def test_negative_status_and_count(books):
    it = books.item()
    books.move(it, "sales", "2", "200.00", _apr(3))
    rep = sv.stock_report(books.stock, books.co, books.fy, _apr(30))
    assert rep["items"][0]["status"] == "negative"
    assert rep["items"][0]["avg_cost"] is None
    assert rep["negative_count"] == 1


def test_as_of_resolution(books):
    fy = books.fy
    assert sv.resolve_as_of(fy, None, today=dt.date(2030, 1, 1)) == fy.end_date
    assert sv.resolve_as_of(fy, None, today=dt.date(2020, 1, 1)) == fy.start_date
    assert sv.resolve_as_of(fy, "2026-05-01") == dt.date(2026, 5, 1)
    with pytest.raises(sv.StockQueryError, match="as_of must lie in"):
        sv.resolve_as_of(fy, "2027-04-01")
    with pytest.raises(sv.StockQueryError):
        sv.resolve_as_of(fy, "01-05-2026")


def test_movements(books, monkeypatch):
    it = books.item()
    books.move(it, "opening", "10", "90000.00", _apr(1))
    books.move(it, "purchase", "20", "190000.00", _apr(5))
    s = books.move(it, "sales", "18", "216000.00", dt.date(2026, 5, 2))
    books.move(it, "sales", "18", "216000.00", dt.date(2026, 5, 2), undo=s)
    m = sv.stock_movements(books.stock, it, books.fy, date_from=None,
                           date_to=None)
    assert m["opening_qty"] == "10.000"
    assert [(r["qty_in"], r["qty_out"], r["value"], r["is_contra"],
             r["balance_qty"]) for r in m["rows"]] == [
        ("20.000", "0.000", "190000.00", False, "30.000"),
        ("0.000", "18.000", "216000.00", False, "12.000"),
        ("18.000", "0.000", "216000.00", True, "30.000")]
    assert m["closing_qty"] == "30.000"
    later = sv.stock_movements(books.stock, it, books.fy,
                               date_from="2026-05-01", date_to="2026-05-31")
    assert later["opening_qty"] == "30.000" and len(later["rows"]) == 2
    with pytest.raises(sv.StockQueryError, match="must lie in"):
        sv.stock_movements(books.stock, it, books.fy, date_from="2026-03-31",
                           date_to=None)
    monkeypatch.setattr(sv, "MOVEMENTS_CAP", 2)
    with pytest.raises(sv.StockQueryError, match="Too many entries"):
        sv.stock_movements(books.stock, it, books.fy, date_from=None,
                           date_to=None)
