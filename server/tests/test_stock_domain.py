"""Plan 0012 BE2 — pure stock rules (no DB)."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

from app.domain import stock


def test_wac_fixture():
    v = stock.valuation(open_qty=D("10"), open_value=D("90000"),
                        pur_qty=D("20"), pur_value=D("190000"),
                        sold_qty=D("18"))
    assert v.close_qty == D("12")
    assert v.avg_cost == D("9333.3333")
    assert v.close_value == D("112000.00")


def test_close_value_multiplies_first():
    # 3 units for 100.00 → avg 33.3333; 2 left: q(2×100/3)=66.67, not 66.67 via
    # avg_4dp (66.6666 → 66.67 too) — use a case where they differ by a paisa
    v = stock.valuation(pur_qty=D("3"), pur_value=D("100.00"), sold_qty=D("0"))
    assert v.close_value == D("100.00")
    v = stock.valuation(pur_qty=D("7"), pur_value=D("1000.00"),
                        sold_qty=D("1"))
    # exact 857.142857… → 857.14; via avg 142.8571×6 = 857.1426 → 857.14
    assert v.close_value == D("857.14")
    v = stock.valuation(pur_qty=D("30000"), pur_value=D("10000.00"),
                        sold_qty=D("15001"))
    # avg 0.3333 × 14999 = 4999.17 but exact 14999/3 = 4999.666… → 4999.67
    assert v.close_value == D("4999.67")
    assert stock.fmt_money(v.avg_cost * v.close_qty) != "4999.67"


@pytest.mark.parametrize("sold", [D("30"), D("31")])
def test_close_le_zero_values_zero(sold):
    v = stock.valuation(open_qty=D("10"), open_value=D("90000"),
                        pur_qty=D("20"), pur_value=D("190000"), sold_qty=sold)
    assert v.close_value == D("0.00")
    assert v.avg_cost == D("9333.3333")


def test_avail_le_zero_avg_null():
    v = stock.valuation(sold_qty=D("2"))
    assert v.avg_cost is None and v.close_qty == D("-2")
    assert v.close_value == D("0.00")
    v = stock.valuation(pur_qty=D("-5"), pur_value=D("-500"))   # later-FY reversal
    assert v.avg_cost is None and v.close_value == D("0.00")


def test_negative_sold_from_later_fy_reversal():
    v = stock.valuation(open_qty=D("5"), open_value=D("500"), sold_qty=D("-2"))
    assert v.close_qty == D("7")
    assert v.close_value == D("700.00")


def test_status_rule():
    assert stock.status(D("-1"), None) == "negative"
    assert stock.status(D("4"), D("5")) == "low"
    assert stock.status(D("5"), D("5")) == "ok"
    assert stock.status(D("0"), None) == "ok"


@pytest.mark.parametrize("raw", [
    "LED Monitor 24in", "  LED   Monitor\t24in ", "LED Monitor 24in",
    "LED Monitor​ 24in".replace("​ ", " ​"),
    "‮LED Monitor 24in", "LED Monitor 24in\n"])
def test_name_variants_normalise_equal(raw):
    assert stock.normalize_name(raw) == "LED Monitor 24in"


def test_name_nfc_and_case_fold_equal():
    a = stock.normalize_name("Café Beans")
    b = stock.normalize_name("Café beans")
    assert a == "Café Beans" and a.lower() == b.lower()


def test_name_length_limits():
    assert stock.normalize_name("x" * 120) == "x" * 120
    with pytest.raises(stock.StockInputError, match="at most 120"):
        stock.normalize_name("x" * 121)
    with pytest.raises(stock.StockInputError, match="required"):
        stock.normalize_name(" ​ ")


def test_hsn_unit_gst_reorder():
    assert stock.parse_hsn("8528") == "8528"
    assert stock.parse_hsn("") is None
    for bad in ("852", "85281", "85a8", "١٢٣٤"):
        with pytest.raises(stock.StockInputError):
            stock.parse_hsn(bad)
    assert stock.parse_unit(None) == "NOS"
    assert stock.parse_unit("kgs") == "KGS"
    with pytest.raises(stock.StockInputError):
        stock.parse_unit("XYZ")
    assert stock.fmt_gst(stock.parse_gst_rate("18.00")) == "18"
    assert stock.fmt_gst(stock.parse_gst_rate("0.25")) == "0.25"
    assert stock.fmt_gst(stock.parse_gst_rate("40")) == "40"
    assert stock.fmt_gst(D("18.0000")) == "18"
    with pytest.raises(stock.StockInputError):
        stock.parse_gst_rate("17")
    assert stock.parse_reorder("5") == D("5.000")
    with pytest.raises(stock.StockInputError):
        stock.parse_reorder("-1")
    with pytest.raises(stock.StockInputError, match="too large"):
        stock.parse_reorder("1" + "0" * 16)


def test_qty_rate_value_parsing():
    assert stock.parse_qty("2") == D("2.000")
    with pytest.raises(stock.StockInputError, match="3 decimal"):
        stock.parse_qty("1.0005")
    with pytest.raises(stock.StockInputError, match="greater than 0"):
        stock.parse_qty("0")
    assert stock.parse_rate("333.33") == D("333.3300")
    with pytest.raises(stock.StockInputError, match="4 decimal"):
        stock.parse_rate("1.00001")
    with pytest.raises(stock.StockInputError, match="too large"):
        stock.parse_rate("1e20")
    assert stock.parse_value("0") == D("0.00")
    with pytest.raises(stock.StockInputError):
        stock.parse_value("1.001")


def test_invariant_message():
    assert stock.invariant_message(D("100"), D("100"), "sales") is None
    assert stock.invariant_message(D("99"), D("100"), "sales") is None
    assert stock.invariant_message(D("1000"), D("999.99"), "purchase") == (
        "Item lines total ₹1000.00 but the purchase lines total only ₹999.99")


def test_s5_fixture_item_tax_intra_and_inter():
    lines = [stock.item_line(D("2"), D("500.00"), D("18"), True),
             stock.item_line(D("3"), D("333.33"), D("5"), True)]
    assert (lines[1].taxable, lines[1].cgst) == (D("999.99"), D("25.00"))
    t = stock.item_totals(lines)
    assert t["by_rate"] == [(D("5"), D("999.99")), (D("18"), D("1000.00"))]
    assert (t["cgst"], t["sgst"], t["igst"]) == (D("115.00"), D("115.00"),
                                                 D("0.00"))
    assert (t["exact"], t["invoice_total"], t["round_off"]) == (
        D("2229.99"), D("2230.00"), D("0.01"))
    inter = [stock.item_line(D("2"), D("500.00"), D("18"), False),
             stock.item_line(D("3"), D("333.33"), D("5"), False)]
    assert [x.igst for x in inter] == [D("180.00"), D("50.00")]
    assert stock.item_totals(inter)["invoice_total"] == D("2230.00")


def test_signed_rule():
    assert stock.signed("purchase", D("2"), D("10"), False) == (D("2"), D("10"))
    assert stock.signed("sales", D("2"), D("10"), False) == (D("-2"), D("-10"))
    assert stock.signed("purchase", D("2"), D("10"), True) == (D("-2"), D("-10"))
    assert stock.signed("sales", D("2"), D("10"), True) == (D("2"), D("10"))
    assert stock.signed("opening", D("1"), D("0"), True) == (D("-1"), D("0"))
