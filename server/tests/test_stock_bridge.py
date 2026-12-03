"""Plan 0012b BE4 — the bridge writes draft item lines for stock lines.

Statuses are recomputed at bridge time with the resolved party; an invoice with
an unresolved line is not drafted (STOCK_UNRESOLVED) while the others are;
Σ item values must satisfy the 0012 posting invariant (STOCK_TOTAL_MISMATCH);
existing drafts are never regenerated.
"""
from __future__ import annotations

from sqlalchemy import text

from test_stock_inbox_api import (L, DOCS, env, invoice, item, put, send,
                                  _party)

BRIDGE = DOCS + "/{}/bridge"


def bridge(client, doc):
    r = client.post(BRIDGE.format(doc))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def voucher(client, vid):
    r = client.get(f"/api/v1/vouchers/{vid}")
    assert r.status_code == 200, r.text
    return r.json()


def _items_of(v):
    body = v.get("voucher", v)
    return body.get("items") or []


def test_purchase_two_stock_lines_and_freight_drafts_and_posts(client):
    env(client)
    angle = item(client)
    bolt = item(client, "Bolt M8", unit="NOS")
    doc = send(client, invoice(
        L("MS ANGLE 40 X 40", qty=100, rate=50.0),
        L("Bolt M8", qty=200, unit="NOS", rate=2.0),
        L("Freight", qty=1, unit="", rate=300.0, hsn="9965", gst=18.0)))
    [res] = bridge(client, doc)
    assert res["status"] == "created", res
    v = voucher(client, res["voucher_id"])
    items = _items_of(v)
    assert len(items) == 2
    by_item = {i["stock_item_id"]: i for i in items}
    a = by_item[angle["id"]]
    assert (a["qty"], a["unit"], a["value"]) == ("100.000", "KGS", "5000.00")
    assert a["rate"] == "50.0000" and a["gst_rate"] == "18"
    assert by_item[bolt["id"]]["value"] == "400.00"
    assert client.post(
        f"/api/v1/vouchers/{res['voucher_id']}/post").status_code == 200
    # a draft exists for the invoice (posted now, so no longer a live draft)
    assert client.get(f"{DOCS}/{doc}").json()["invoices"][0]["party_id"]


def test_unresolved_invoice_blocks_only_itself_then_rebridge(client):
    env(client)
    item(client)
    ok1 = invoice(L("MS Angle 40x40"))
    bad = invoice(L("MS Angle 40x40"), L("Mystery goods"),
                  L("MS Angle 40x40", qty=None, amount=100))
    ok3 = invoice(L("MS Angle 40x40", qty=5))
    doc = send(client, ok1, bad, ok3)
    r = bridge(client, doc)
    assert [x["status"] for x in r] == ["created", "error", "created"]
    assert r[1]["error_code"] == "STOCK_UNRESOLVED"
    assert r[1]["message"] == ("Line 2: needs a stock item; "
                               "Line 3: Enter the quantity")
    v1, v3 = r[0]["voucher_id"], r[2]["voucher_id"]
    # resolve line 2 as not-stock and line 3 by giving it a quantity
    assert put(client, "Mystery goods", None).status_code == 200
    d = client.get(f"{DOCS}/{doc}").json()
    inv = d["invoices"][1]
    inv["items"][2]["quantity"] = "4"
    inv["items"][2]["rate"] = "25"
    rr = client.put(f"{DOCS}/{doc}/extraction", json={"invoices": d["invoices"]})
    assert rr.status_code == 200, rr.text
    r2 = bridge(client, doc)
    assert [x["status"] for x in r2] == ["existing", "created", "existing"]
    assert r2[0]["voucher_id"] == v1 and r2[2]["voucher_id"] == v3


def test_needs_unit_blocks(client):
    env(client)
    item(client, "Bolt M8", unit="NOS")
    doc = send(client, invoice(L("Bolt M8", unit="KGS")))
    [r] = bridge(client, doc)
    assert r["error_code"] == "STOCK_UNRESOLVED"
    assert r["message"].startswith("Line 1: Invoice says KGS; the item is in NOS")


def test_total_mismatch(client):
    env(client)
    item(client)
    # no taxable_value: the bridge values the line from `amount` (reading value) but the
    # classified nominal only counts taxable_value (0) → Σ items > nominal
    bad = L("MS Angle 40x40", qty=10, rate=5.0, amount=500.0)
    bad.taxable_value = None
    doc = send(client, invoice(bad))
    [r] = bridge(client, doc)
    assert r["status"] == "error", r
    assert r["error_code"] == "STOCK_TOTAL_MISMATCH", r
    assert r["message"] == ("Stock lines total ₹50.00 but the invoice's "
                            "purchase lines total ₹0.00")


def test_stock_disabled_at_bridge_makes_no_item_lines(client, engine):
    _o, a, _b = env(client)
    doc = send(client, invoice(L("Unmapped thing")))
    with engine.begin() as c:
        c.execute(text("UPDATE companies SET stock_enabled = false "
                       "WHERE id = :c"), {"c": a})
    [r] = bridge(client, doc)
    assert r["status"] == "created"
    assert _items_of(voucher(client, r["voucher_id"])) == []


def test_existing_draft_never_regenerated(client):
    env(client)
    item(client)
    doc = send(client, invoice(L("MS Angle 40x40")))
    [r] = bridge(client, doc)
    assert len(_items_of(voucher(client, r["voucher_id"]))) == 1
    [r2] = bridge(client, doc)
    assert r2["status"] == "existing" and r2["voucher_id"] == r["voucher_id"]
    assert len(_items_of(voucher(client, r["voucher_id"]))) == 1


def test_party_scoped_mapping_applies_only_to_its_party(client):
    env(client)
    bharat = _party(client, "Bharat Steels")
    assert put(client, "Service charges", None,
               party_id=bharat).status_code == 200
    d1 = send(client, invoice(L("Service charges", hsn="7216"),
                              party="Bharat Steels", gstin=""))
    d2 = send(client, invoice(L("Service charges", hsn="7216"),
                              party="Other Traders", gstin=""))
    [a] = bridge(client, d1)
    [b] = bridge(client, d2)
    assert a["status"] == "created", a
    assert b["error_code"] == "STOCK_UNRESOLVED", b
