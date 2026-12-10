"""Plan 0012 BE8 — the stock API contract (contract_version 1), pinned.

Key sets of S1–S8, the error strings, the number formats (qty 3 dp, money
2 dp, rate/avg 4 dp, GST rate normalised) and the fixed UQC list. A change here
is a contract change: follow the plan's change procedure.
"""
from __future__ import annotations

import re

from app.domain import stock as sd
from app.services import (fy_close, opening_balances, posting, stock_items,
                          stock_valuation, vouchers)
from app.domain import manual_entry

from test_accounting_api import _create_fy, _org_company

S1_KEYS = {"fy_id", "fy_label", "as_of", "units", "items", "totals",
           "negative_count"}
S1_ITEM_KEYS = {"id", "name", "unit", "group_id", "group_name",  # 0015
                 "hsn_sac", "gst_rate", "reorder_level",
                "open_qty", "open_value", "pur_qty", "pur_value", "sold_qty",
                "close_qty", "avg_cost", "close_value", "status",
                "can_edit_unit", "can_delete",
    "cess_rate"}  # plan 0018 E3
S1_TOTAL_KEYS = {"open_value", "pur_value", "close_value"}
S1_STATUSES = {"ok", "low", "negative"}
S5_ITEM_KEYS = {"line_no", "stock_item_id", "name", "unit", "qty", "rate",
                "taxable_value", "gst_rate", "cgst", "sgst", "igst",
    "cess_rate", "cess"}  # plan 0018 E3
S5_CHECK_KEYS = {"stock_item_id", "name", "qty_before", "qty_after", "status",
                 "message"}
S6_KEYS = {"fy_id", "fy_label", "editable", "reason_not_editable", "lines",
           "total_value"}
S6_LINE_KEYS = {"stock_item_id", "name", "unit", "qty", "value", "rate"}
S7_KEYS = {"item", "fy_id", "from", "to", "opening_qty", "rows",
           "closing_qty"}
S7_ITEM_KEYS = {"id", "name", "unit"}
S7_ROW_KEYS = {"date", "voucher_id", "voucher_number", "voucher_type", "party",
               "qty_in", "qty_out", "value", "is_contra", "balance_qty"}
S8_VOUCHER_ITEM_KEYS = {"line_no", "stock_item_id", "name", "qty", "unit",
                        "rate", "value", "gst_rate", "is_contra",
    "cess_rate"}  # plan 0018 E3
S8_CLOSE_STOCK_KEYS = {"carried_value", "retained_earnings_adjustment",
                       "not_carried"}
UNITS = ["NOS", "PCS", "BOX", "SET", "PAC", "KGS", "GMS", "TON", "LTR", "MLT",
         "MTR", "CMS", "SQM", "SQF", "BAG", "BTL", "CAN", "DOZ", "PRS", "ROL",
         "OTH"]

QTY = re.compile(r"^-?\d+\.\d{3}$")
MONEY = re.compile(r"^-?\d+\.\d{2}$")
RATE = re.compile(r"^-?\d+\.\d{4}$")
GST = re.compile(r"^(0|[1-9]\d*)(\.\d*[1-9])?$")


def test_error_strings_are_pinned():
    assert stock_items.STOCK_OFF == "Stock is turned off for this company"
    assert stock_items.UNIT_LOCKED == "Unit can't change after the item is used"
    assert manual_entry.EITHER_ITEMS == \
        "Send either items or taxable value, not both"
    assert vouchers.STOCK_IN_HAND_REFUSED == \
        "Stock-in-Hand is set from stock items"
    assert posting.ITEMS_ONLY_SALES_PURCHASE == \
        "Item lines are only allowed on Sales and Purchase"
    assert posting.OPENING_STOCK_MISMATCH == \
        "Opening stock lines don't add up to the Stock-in-Hand opening"
    assert opening_balances.STOCK_FROM_ITEMS == \
        "Opening stock comes from stock items"
    assert stock_valuation.TOO_MANY == \
        "Too many entries for one page; choose a shorter date range"
    from decimal import Decimal
    assert sd.invariant_message(Decimal("1000"), Decimal("999.99"), "sales") \
        == "Item lines total ₹1000.00 but the sales lines total only ₹999.99"
    assert list(sd.UNITS) == UNITS


def test_gst_rate_format():
    from decimal import Decimal
    for raw, out in (("18", "18"), ("18.0000", "18"), ("0.25", "0.25"),
                     ("0.2500", "0.25"), ("40", "40"), ("0", "0"),
                     ("3.0", "3")):
        assert sd.fmt_gst(Decimal(raw)) == out


def _check_formats(row, qty=(), money=(), rate=()):
    for k in qty:
        assert QTY.match(row[k]), (k, row[k])
    for k in money:
        assert MONEY.match(row[k]), (k, row[k])
    for k in rate:
        assert row[k] is None or RATE.match(row[k]), (k, row[k])


def test_shapes_over_the_api(client):
    _org_company(client)
    fy = _create_fy(client)
    cus = client.post("/api/v1/ledgers", json={
        "kind": "customer", "name": "Acme", "state_code": "27"}).json()[
        "ledger"]["id"]
    r = client.post("/api/v1/stock-items", json={
        "name": "LED", "gst_rate": "18.00", "reorder_level": "1"})
    assert r.status_code == 201 and set(r.json()) == {"item"}
    item = r.json()["item"]
    assert set(item) == S1_ITEM_KEYS and item["gst_rate"] == "18"
    pen = client.post("/api/v1/stock-items", json={
        "name": "Pen", "gst_rate": "0.25"}).json()["item"]
    assert pen["gst_rate"] == "0.25"
    p = client.patch(f"/api/v1/stock-items/{pen['id']}",
                     json={"reorder_level": "2"})
    assert p.status_code == 200 and set(p.json()) == {"item"}

    # S6
    r = client.put("/api/v1/stock/opening", json={"lines": [
        {"stock_item_id": item["id"], "qty": "10", "value": "90000"}]})
    assert set(r.json()) == {"opening_stock"}
    os_ = r.json()["opening_stock"]
    assert set(os_) == S6_KEYS and set(os_["lines"][0]) == S6_LINE_KEYS
    _check_formats(os_["lines"][0], qty=["qty"], money=["value"], rate=["rate"])
    assert MONEY.match(os_["total_value"])
    assert set(client.get("/api/v1/stock/opening").json()) == {"opening_stock"}

    # S5 + S8 voucher items
    body = {"type": "sales", "fy_id": fy, "date": "2026-04-30",
            "party_ledger_id": cus, "items": [
                {"stock_item_id": item["id"], "qty": "12", "rate": "100"}]}
    pv = client.post("/api/v1/entries/preview", json=body).json()["preview"]
    assert set(pv["items"][0]) == S5_ITEM_KEYS
    _check_formats(pv["items"][0], qty=["qty"],
                   money=["taxable_value", "cgst", "sgst", "igst"],
                   rate=["rate"])
    assert GST.match(pv["items"][0]["gst_rate"])
    chk, = pv["stock_checks"]
    assert set(chk) == S5_CHECK_KEYS and chk["status"] in {"ok", "warn"}
    _check_formats(chk, qty=["qty_before", "qty_after"])
    v = client.post("/api/v1/entries", json=body).json()["voucher"]
    assert set(v["items"][0]) == S8_VOUCHER_ITEM_KEYS
    _check_formats(v["items"][0], qty=["qty"], money=["value"], rate=["rate"])
    assert client.post(f"/api/v1/vouchers/{v['id']}/post").status_code == 200
    jv = client.get(f"/api/v1/vouchers/{v['id']}").json()["voucher"]
    assert jv["items"][0]["is_contra"] is False

    # S1
    s1 = client.get("/api/v1/stock-items", params={"fy_id": fy}).json()
    assert set(s1) == {"stock"}
    st = s1["stock"]
    assert set(st) == S1_KEYS and st["units"] == UNITS
    assert set(st["totals"]) == S1_TOTAL_KEYS
    assert isinstance(st["negative_count"], int) and st["negative_count"] == 1
    row = next(x for x in st["items"] if x["id"] == item["id"])
    assert set(row) == S1_ITEM_KEYS and row["status"] in S1_STATUSES
    _check_formats(row, qty=["open_qty", "pur_qty", "sold_qty", "close_qty",
                             "reorder_level"],
                   money=["open_value", "pur_value", "close_value"],
                   rate=["avg_cost"])
    assert (row["close_qty"], row["status"], row["close_value"]) == (
        "-2.000", "negative", "0.00")
    assert client.get("/api/v1/stock-items", params={
        "fy_id": fy, "as_of": "2030-01-01"}).status_code == 422

    # S7
    mv = client.get(f"/api/v1/stock-items/{item['id']}/movements").json()
    assert set(mv) == {"movements"}
    m = mv["movements"]
    assert set(m) == S7_KEYS and set(m["item"]) == S7_ITEM_KEYS
    assert set(m["rows"][0]) == S7_ROW_KEYS
    _check_formats(m["rows"][0], qty=["qty_in", "qty_out", "balance_qty"],
                   money=["value"])
    assert (m["opening_qty"], m["closing_qty"], m["rows"][0]["party"],
            m["rows"][0]["voucher_type"]) == ("10.000", "-2.000", "Acme",
                                              "Sales")

    # S4
    assert client.delete(f"/api/v1/stock-items/{pen['id']}").status_code == 204
    r = client.delete(f"/api/v1/stock-items/{item['id']}")
    assert (r.status_code, r.json()["detail"]) == (409, '"LED" is used in vouchers')

    # S8 close + K7 source
    k7 = client.get(f"/api/v1/financial-years/{fy}/opening-balances").json()
    assert {x["source"] for x in k7["opening"]["lines"]} <= {
        "manual", "stock_items"}
    fy2 = client.post("/api/v1/financial-years", json={
        "start_date": "2027-04-01", "end_date": "2028-03-31",
        "label": "2027-28"}).json()["financial_year"]["id"]
    close = client.post(f"/api/v1/financial-years/{fy}/close",
                        json={"new_fy_id": fy2}).json()
    assert set(close) == {"opening_voucher", "stock"}
    assert set(close["stock"]) == S8_CLOSE_STOCK_KEYS
    assert close["stock"]["not_carried"] == [
        {"stock_item_id": item["id"], "name": "LED", "close_qty": "-2.000"}]
    assert MONEY.match(close["stock"]["carried_value"])
    assert fy_close.stock_summary  # exported for the route


def test_s3_null_clears_only_hsn_and_reorder(client):
    """Clarification (2026-12-02): S3 ``null`` clears ``hsn_sac`` /
    ``reorder_level``; ``null`` for any other key is 422."""
    _org_company(client)
    _create_fy(client)
    it = client.post("/api/v1/stock-items", json={
        "name": "LED", "gst_rate": "18", "hsn_sac": "8528",
        "reorder_level": "5"}).json()["item"]
    r = client.patch(f"/api/v1/stock-items/{it['id']}",
                     json={"hsn_sac": None, "reorder_level": None})
    assert r.status_code == 200, r.text
    assert (r.json()["item"]["hsn_sac"], r.json()["item"]["reorder_level"]) \
        == (None, None)
    for key in ("name", "gst_rate", "unit"):
        r = client.patch(f"/api/v1/stock-items/{it['id']}", json={key: None})
        assert r.status_code == 422, (key, r.text)
        assert isinstance(r.json()["detail"], str)
