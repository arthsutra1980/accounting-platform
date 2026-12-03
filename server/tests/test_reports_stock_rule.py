"""Plan 0014 step 1.1 — the shared stock-value rule (D3) and FY dates (D6)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from app.domain import stock as sd
from app.services import fy_dates
from app.services import stock_valuation as sv

from test_accounting_api import _create_fy, _org_company
from test_stock_valuation import _apr, books  # noqa: F401 (fixture)


def test_below_zero_counts_nothing_and_is_listed():
    vals = {
        "in": sd.valuation(pur_qty=D("10"), pur_value=D("1000.00")),
        "below": sd.valuation(pur_qty=D("1"), pur_value=D("100.00"),
                              sold_qty=D("6")),
        "empty": sd.valuation(pur_qty=D("2"), pur_value=D("50.00"),
                              sold_qty=D("2")),
    }
    assert [i for i, _ in sv.counted_items(vals)] == ["in"]
    assert sv.not_counted(vals) == [("below", D("-5"))]
    assert sv.counted_value(vals) == D("1000.00")


def test_closing_stock_value_equals_the_s1_total(books):  # noqa: F811
    good, bad = books.item(name="A"), books.item(name="B")
    books.move(good, "opening", "10", "90000.00", _apr(1))
    books.move(good, "purchase", "20", "190000.00", _apr(5))
    books.move(good, "sales", "18", "216000.00", _apr(6))
    books.move(bad, "sales", "5", "500.00", _apr(7))
    value = sv.closing_stock_value(books.stock, books.fy, _apr(30))
    assert value == D("112000.00")
    s1 = sv.stock_report(books.stock, books.co, books.fy, _apr(30))
    assert sd.fmt_money(value) == s1["totals"]["close_value"]
    vals = sv.stock_valuation(books.stock, books.fy, _apr(30))
    assert sv.not_counted(vals) == [(bad.id, D("-5.000"))]


def test_ranges_default_and_refuse(books):  # noqa: F811
    fy = books.fy
    assert fy_dates.resolve_range(fy, None, None, today=dt.date(2026, 12, 3)) \
        == (fy.start_date, dt.date(2026, 12, 3))
    for bad_from, bad_to, message in (
            ("2026-02-30", None, "from must be a date"),
            (None, "2027-04-01", "to must lie in"),
            ("2026-05-02", "2026-05-01", "from must not be after to")):
        with pytest.raises(fy_dates.QueryInputError, match=message):
            fy_dates.resolve_range(fy, bad_from, bad_to)
    # the stock service still exposes the same names
    assert sv.resolve_as_of is fy_dates.resolve_as_of
    assert sv.StockQueryError is fy_dates.QueryInputError


def test_impossible_date_is_422(client):
    _org_company(client)
    _create_fy(client)
    r = client.get("/api/v1/stock-items", params={"as_of": "2026-02-30"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "as_of must be a date (YYYY-MM-DD)"
