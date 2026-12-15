"""Plan 0018 E3 — cess over the API (contract E-C1…E-C4, E-C7): ``cess_rate``
on stock groups / items, money-only and item-line cess on entries, the cess
ledgers created on first use, note limits with cess, and cess in GSTR-1, 3B
and the registers.

Company in Maharashtra (27); customer Reg Intra (27, GSTIN).
S0001: 1 car @ 1,00,000, GST 28% + cess 12% → CGST 14,000, SGST 14,000,
cess 12,000, total 1,40,000."""
from __future__ import annotations

from test_accounting_api import (_create_fy, _new_client,  # noqa: F401
                                 _org_company)
from test_credit_notes_api import _create, _entry, _post, _preview
from test_entries_api import _ledger

GSTIN_CO = "27AAAAA0000A1Z2"
REG_INTRA = "27CCCCC3333C1Z2"
MAY = "2026-05"


def _setup(client):
    _org_company(client, gstin=GSTIN_CO)
    fy = _create_fy(client)
    ids = {"cust": _ledger(client, {"kind": "customer", "name": "Reg Intra",
                                    "gstin": REG_INTRA}),
           "sup": _ledger(client, {"kind": "supplier", "name": "Motor Co",
                                   "state_code": "27"})}
    return fy, ids


def _group(client, **body):
    r = client.post("/api/v1/stock-groups", json=body)
    assert r.status_code == 201, r.text
    return r.json()["stock_group"]


def _item(client, **body):
    r = client.post("/api/v1/stock-items", json=body)
    assert r.status_code == 201, r.text
    return r.json()["item"]


# --- masters (E-C4) ---------------------------------------------------------------------
def test_cess_rate_on_groups_and_items(client):
    _setup(client)
    cars = _group(client, name="Cars", gst_rate="28", cess_rate="12")
    assert cars["cess_rate"] == "12"
    plain = _group(client, name="Spares")
    assert plain["cess_rate"] is None
    r = client.patch(f"/api/v1/stock-groups/{cars['id']}",
                     json={"cess_rate": "15.5"})
    assert r.status_code == 200 and r.json()["stock_group"]["cess_rate"] == \
        "15.5"
    for bad, msg in (("401", "cess_rate must be from 0 to 400"),
                     ("abc", "cess_rate must be a decimal string")):
        r = client.post("/api/v1/stock-groups", json={"name": "X",
                                                      "cess_rate": bad})
        assert r.status_code == 422 and msg in r.json()["detail"]

    # an item in the group takes its cess (copy on create, no inheritance)
    car = _item(client, name="Car", group_id=cars["id"], unit="NOS")
    assert car["cess_rate"] == "15.5" and car["gst_rate"] == "28"
    tyre = _item(client, name="Tyre", gst_rate="28")
    assert tyre["cess_rate"] is None
    r = client.patch(f"/api/v1/stock-items/{tyre['id']}",
                     json={"cess_rate": "3"})
    assert r.status_code == 200, r.text
    assert r.json()["item"]["cess_rate"] == "3"
    r = client.patch(f"/api/v1/stock-items/{tyre['id']}",
                     json={"cess_rate": None})
    assert r.json()["item"]["cess_rate"] is None
    r = client.patch(f"/api/v1/stock-items/{tyre['id']}",
                     json={"cess_rate": "-1"})
    assert r.status_code == 422
    # editing the group later never touches its items
    client.patch(f"/api/v1/stock-groups/{cars['id']}", json={"cess_rate": "1"})
    items = {x["name"]: x for x in client.get(
        "/api/v1/stock-items").json()["stock"]["items"]}
    assert items["Car"]["cess_rate"] == "15.5"
    groups = {x["name"]: x for x in client.get(
        "/api/v1/stock-groups").json()["stock_groups"]}
    assert groups["Cars"]["cess_rate"] == "1"


# --- entries (E-C3) ----------------------------------------------------------------------
def test_item_sale_with_cess_posts_and_balances(client):
    fy, ids = _setup(client)
    car = _item(client, name="Car", gst_rate="28", cess_rate="12",
                hsn_sac="8703")
    body = _entry(fy, ids, "sales", "cust", items=[
        {"stock_item_id": car["id"], "qty": "1", "rate": "100000"}])
    p = _preview(client, body)
    assert p["tax"]["cess"] == "12000.00"
    assert p["tax"]["cgst"] == p["tax"]["sgst"] == "14000.00"
    assert p["tax"]["invoice_total"] == "140000.00"
    cess_line = next(x for x in p["lines"] if x["ledger_name"] == "Output Cess")
    assert cess_line["credit"] == "12000.00" and cess_line["will_create"]
    assert p["items"][0]["cess_rate"] == "12"

    v = _create(client, body)
    assert v["items"][0]["cess_rate"] == "12"
    v = _post(client, v["id"])
    assert v["gst_lines"][0]["cess"] == "12000.00"
    led = next(x for x in client.get("/api/v1/ledgers").json()["ledgers"]
               if x["code"] == "OUTPUT_CESS")
    assert led["name"] == "Output Cess" and led["is_system"]
    tb = client.get("/api/v1/trial-balance",
                    params={"fy_id": fy}).json()["trial_balance"]
    assert tb["balanced"] is True
    assert tb["total_debit"] == "140000.00"


def test_money_only_cess_and_errors(client):
    fy, ids = _setup(client)
    body = _entry(fy, ids, "purchase", "sup", taxable_value="10000.00",
                  gst_rate="28", cess_rate="12")
    p = _preview(client, body)
    assert ("Input Cess", "1200.00") in [(x["ledger_name"], x["debit"])
                                         for x in p["lines"]]
    assert p["tax"]["invoice_total"] == "14000.00"
    assert p["gst"]["lines"][0]["cess"] == "1200.00"
    d = _preview(client, {**body, "cess_rate": "401"}, expect=422)
    assert d == "cess_rate must be from 0 to 400"
    car = _item(client, name="Car", gst_rate="28")
    d = _preview(client, _entry(fy, ids, "sales", "cust", cess_rate="12",
                                items=[{"stock_item_id": car["id"],
                                        "qty": "1", "rate": "10"}]),
                 expect=422)
    assert d == ("cess_rate goes on each item line (items[].cess_rate) when "
                 "sending items")
    d = _preview(client, _entry(fy, ids, "sales", "cust", items=[
        {"stock_item_id": car["id"], "qty": "1", "rate": "10",
         "cess_rate": "x"}]), expect=422)
    assert "items[0].cess_rate" in d


def test_credit_note_follows_invoice_cess_and_limit(client):
    fy, ids = _setup(client)
    car = _item(client, name="Car", gst_rate="28", cess_rate="12",
                hsn_sac="8703")
    s1 = _post(client, _create(client, _entry(
        fy, ids, "sales", "cust", items=[
            {"stock_item_id": car["id"], "qty": "2", "rate": "100000"}]))[
        "id"])
    # the item's cess changes after the invoice; a return uses the invoice's
    client.patch(f"/api/v1/stock-items/{car['id']}", json={"cess_rate": "20"})
    cn = _entry(fy, ids, "credit_note", "cust", date="2026-05-10",
                note_reason="return", against_voucher_id=s1["id"],
                items=[{"stock_item_id": car["id"], "qty": "1",
                        "rate": "100000"}])
    p = _preview(client, cn)
    assert p["items"][0]["cess_rate"] == "12"
    assert p["tax"]["cess"] == "12000.00"
    assert p["note_balance"]["by_rate"][0]["cess"] == "24000.00"
    # a price-change note claiming more cess than is left → 409
    over = _entry(fy, ids, "credit_note", "cust", date="2026-05-10",
                  note_reason="price_change", against_voucher_id=s1["id"],
                  taxable_value="10000.00", gst_rate="28", cess_rate="400")
    d = _create(client, over, expect=409)
    assert d == "Only ₹24,000.00 Cess at 28% is left to credit on S0001"


# --- returns (E-C7) ----------------------------------------------------------------------
def test_cess_in_returns_and_registers(client):
    fy, ids = _setup(client)
    _post(client, _create(client, _entry(
        fy, ids, "sales", "cust", taxable_value="100000.00", gst_rate="28",
        cess_rate="12"))["id"])
    _post(client, _create(client, _entry(
        fy, ids, "purchase", "sup", taxable_value="20000.00", gst_rate="28",
        cess_rate="15", party_invoice_no="M/1",
        party_invoice_date="2026-05-01"))["id"])
    g1 = client.get("/api/v1/gst/gstr1", params={"period": MAY}).json()
    [row] = g1["sections"]["b2b"]
    assert (row["cess"], row["invoice_value"]) == ("12000.00", "140000.00")
    assert g1["sections"]["hsn_b2b"][0]["cess"] == "12000.00"
    b = client.get("/api/v1/gst/gstr3b", params={"period": MAY}).json()
    assert b["3_1"]["a"]["cess"] == "12000.00"
    assert b["4"]["a5"]["cess"] == "3000.00"
    cess = next(h for h in b["6_1"]["heads"] if h["head"] == "Cess")
    assert cess["paid_by"]["cess"] == "3000.00" and cess["cash"] == "9000.00"
    reg = client.get("/api/v1/gst/registers/input",
                     params={"period": MAY}).json()
    assert reg["rows"][0]["cess"] == "3000.00"
    assert reg["rows"][0]["total"] == "28600.00"   # 20,000 + 2,800×2 + 3,000
