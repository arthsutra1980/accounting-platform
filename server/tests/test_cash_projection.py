"""Plan 0010 BE8 — the pure cash/bank projection (K9 maths)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from app.domain import cash_projection as cp

END = date(2027, 3, 31)


def test_before_after_and_lowest_on_the_voucher_date():
    rows = [(date(2026, 4, 1), D("1500"), D("0"))]
    p = cp.project(rows, D("-2500"), date(2026, 12, 1), END)
    assert (p.before, p.after, p.lowest, p.lowest_on) == (
        D("1500.00"), D("-1000.00"), D("-1000.00"), date(2026, 12, 1))
    chk = cp.check(p, kind="cash", ledger_name="Cash", effect=D("-2500"))
    assert chk.status == "block"
    assert chk.message == ("Cash would go ₹1,000.00 below zero on 1-Dec-2026. "
                           "Record the cash coming in first.")


def test_back_dated_payment_dips_a_later_date():
    rows = [(date(2026, 4, 1), D("5000"), D("0")),       # opening
            (date(2026, 6, 10), D("0"), D("4000"))]      # posted later spend
    # a back-dated payment of 2000 on 1 May is fine on 1 May (3000) ...
    p = cp.project(rows, D("-2000"), date(2026, 5, 1), END)
    assert p.after == D("3000.00")
    # ... but 10 June drops to -1000
    assert (p.lowest, p.lowest_on) == (D("-1000.00"), date(2026, 6, 10))
    assert cp.check(p, kind="cash", ledger_name="Cash",
                    effect=D("-2000")).status == "block"


def test_same_day_rows_count_as_before_and_rows_after_fy_end_ignored():
    rows = [(date(2026, 5, 1), D("100"), D("0")),
            (date(2027, 4, 5), D("0"), D("99999"))]
    p = cp.project(rows, D("-100"), date(2026, 5, 1), END)
    assert (p.before, p.after, p.lowest) == (D("100.00"), D("0.00"), D("0.00"))
    assert cp.check(p, kind="cash", ledger_name="Cash",
                    effect=D("-100")).status == "ok"


def test_bank_warns_and_receipts_are_ok():
    p = cp.project([], D("-25000"), date(2026, 7, 1), END)
    chk = cp.check(p, kind="bank", ledger_name="HDFC", effect=D("-25000"))
    assert chk.status == "warn" and "₹25,000.00" in chk.message
    # money coming in is ok even while the ledger is already negative
    rows = [(date(2026, 4, 2), D("0"), D("500"))]
    p = cp.project(rows, D("100"), date(2026, 7, 1), END)
    assert p.lowest < 0
    assert cp.check(p, kind="cash", ledger_name="Cash",
                    effect=D("100")).status == "ok"


def test_indian_grouping():
    assert cp.format_inr(D("150000")) == "₹1,50,000.00"
    assert cp.format_inr(D("-12345678.5")) == "₹1,23,45,678.50"
    assert cp.format_inr(D("999")) == "₹999.00"
    assert cp.format_day(date(2027, 1, 9)) == "9-Jan-2027"
