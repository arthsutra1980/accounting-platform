"""Plan 0012 BE6 — New entry "With items" (S5) + voucher ``items`` (S8)."""
from __future__ import annotations

import pytest

from test_accounting_api import _create_fy, _org_company

ITEM_KEYS = {"line_no", "stock_item_id", "name", "unit", "qty", "rate",
             "taxable_value", "gst_rate", "cgst", "sgst", "igst",
    "cess_rate", "cess"}  # plan 0018 E3
CHECK_KEYS = {"stock_item_id", "name", "qty_before", "qty_after", "status",
              "message"}
V_ITEM_KEYS = {"line_no", "stock_item_id", "name", "qty", "unit", "rate",
               "value", "gst_rate", "is_contra",
    "cess_rate"}  # plan 0018 E3


def _ledger(client, body):
    r = client.post("/api/v1/ledgers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ledger"]["id"]


@pytest.fixture()
def books(client):
    _org_company(client)                                 # company state 27
    fy = _create_fy(client)
    ids = {"intra": _ledger(client, {"kind": "customer", "name": "Local Co",
                                     "state_code": "27"}),
           "inter": _ledger(client, {"kind": "customer", "name": "Far Co",
                                     "state_code": "29"}),
           "supplier": _ledger(client, {"kind": "supplier", "name": "Maker",
                                        "state_code": "27"})}
    for key, name, rate in (("A", "LED Monitor 24in", "18"),
                            ("B", "Cable", "5"), ("Z", "Book", "0")):
        r = client.post("/api/v1/stock-items",
                        json={"name": name, "gst_rate": rate})
        assert r.status_code == 201, r.text
        ids[key] = r.json()["item"]["id"]
    return client, fy, ids


def _intent(fy, ids, party="intra", items=None, type_="sales", **kw):
    body = {"type": type_, "fy_id": fy, "date": "2026-04-30",
            "party_ledger_id": ids[party], "place_of_supply": "auto",
            "items": items if items is not None else [
                {"stock_item_id": ids["A"], "qty": "2", "rate": "500.00",
                 "gst_rate": "18"},
                {"stock_item_id": ids["B"], "qty": "3", "rate": "333.33"}]}
    body.update(kw)
    return body


def _lines(p):
    return [(x["ledger_name"], x["role"], x["debit"], x["credit"])
            for x in p["lines"]]


def test_s5_fixture_intra(books):
    client, fy, ids = books
    r = client.post("/api/v1/entries/preview", json=_intent(fy, ids))
    assert r.status_code == 200, r.text
    p = r.json()["preview"]
    assert _lines(p) == [
        ("Local Co", "party", "2230.00", "0.00"),
        ("Sales GST 5%", "nominal", "0.00", "999.99"),
        ("Sales GST 18%", "nominal", "0.00", "1000.00"),
        ("Output CGST", "tax", "0.00", "115.00"),
        ("Output SGST", "tax", "0.00", "115.00"),
        ("Round Off", "round_off", "0.00", "0.01")]
    assert p["tax"] == {"split": "cgst_sgst", "cgst": "115.00",
                        "sgst": "115.00", "igst": "0.00", "round_off": "0.01",
                        "invoice_total": "2230.00",
                        "reverse_charge": False, "cess": "0.00"}
    assert [set(x) for x in p["items"]] == [ITEM_KEYS] * 2
    assert [(x["line_no"], x["name"], x["unit"], x["qty"], x["rate"],
             x["taxable_value"], x["gst_rate"], x["cgst"], x["sgst"],
             x["igst"]) for x in p["items"]] == [
        (1, "LED Monitor 24in", "NOS", "2.000", "500.0000", "1000.00", "18",
         "90.00", "90.00", "0.00"),
        (2, "Cable", "NOS", "3.000", "333.3300", "999.99", "5", "25.00",
         "25.00", "0.00")]
    assert p["balanced"] is True and p["total_debit"] == "2230.00"
    # no stock yet: both items would go below zero (warn, never block)
    assert [set(x) for x in p["stock_checks"]] == [CHECK_KEYS] * 2
    assert [(x["qty_before"], x["qty_after"], x["status"])
            for x in p["stock_checks"]] == [
        ("0.000", "-2.000", "warn"), ("0.000", "-3.000", "warn")]
    assert p["stock_checks"][0]["message"] == \
        "LED Monitor 24in would be 2 NOS below zero after this sale."


def test_s5_fixture_inter_and_post_equals_preview(books):
    client, fy, ids = books
    body = _intent(fy, ids, party="inter")
    p = client.post("/api/v1/entries/preview", json=body).json()["preview"]
    assert [(x["ledger_name"], x["credit"]) for x in p["lines"]
            if x["role"] == "tax"] == [("Output IGST", "230.00")]
    assert [x["igst"] for x in p["items"]] == ["180.00", "50.00"]
    assert p["tax"]["invoice_total"] == "2230.00"
    r = client.post("/api/v1/entries", json=body)
    assert r.status_code == 201, r.text
    v = r.json()["voucher"]
    assert [set(x) for x in v["items"]] == [V_ITEM_KEYS] * 2
    assert [(x["name"], x["qty"], x["rate"], x["value"], x["gst_rate"],
             x["is_contra"]) for x in v["items"]] == [
        ("LED Monitor 24in", "2.000", "500.0000", "1000.00", "18", False),
        ("Cable", "3.000", "333.3300", "999.99", "5", False)]
    posted = client.post(f"/api/v1/vouchers/{v['id']}/post")
    assert posted.status_code == 200, posted.text
    got = sorted((ln["debit"], ln["credit"]) for ln in
                 posted.json()["voucher"]["lines"])
    want = sorted((x["debit"], x["credit"]) for x in p["lines"])
    assert got == want
    s1 = {x["name"]: x for x in client.get("/api/v1/stock-items").json()[
        "stock"]["items"]}
    assert (s1["LED Monitor 24in"]["sold_qty"],
            s1["LED Monitor 24in"]["status"]) == ("2.000", "negative")


def test_purchase_then_sale_checks_and_repeated_item(books):
    client, fy, ids = books
    pur = _intent(fy, ids, party="supplier", type_="purchase", items=[
        {"stock_item_id": ids["A"], "qty": "3", "rate": "400"}],
        date="2026-04-20")
    pp = client.post("/api/v1/entries/preview", json=pur).json()["preview"]
    assert pp["stock_checks"] == []
    assert _lines(pp)[0] == ("Purchase GST 18%", "nominal", "1200.00", "0.00")
    v = client.post("/api/v1/entries", json=pur).json()["voucher"]
    assert client.post(f"/api/v1/vouchers/{v['id']}/post").status_code == 200
    sale = _intent(fy, ids, items=[
        {"stock_item_id": ids["A"], "qty": "2", "rate": "500"},
        {"stock_item_id": ids["A"], "qty": "3", "rate": "500"}])
    p = client.post("/api/v1/entries/preview", json=sale).json()["preview"]
    assert [(x["name"], x["qty_before"], x["qty_after"], x["status"],
             x["message"]) for x in p["stock_checks"]] == [
        ("LED Monitor 24in", "3.000", "-2.000", "warn",
         "LED Monitor 24in would be 2 NOS below zero after this sale.")]
    # dated before the purchase → nothing held yet
    early = dict(sale, date="2026-04-10", items=sale["items"][:1])
    c = client.post("/api/v1/entries/preview", json=early).json()["preview"]
    assert c["stock_checks"][0]["qty_before"] == "0.000"
    ok = dict(sale, items=sale["items"][:1])
    c = client.post("/api/v1/entries/preview", json=ok).json()["preview"]
    assert (c["stock_checks"][0]["status"],
            c["stock_checks"][0]["message"]) == ("ok", None)


def test_exempt_item_and_amount_only_unchanged(books):
    client, fy, ids = books
    p = client.post("/api/v1/entries/preview", json=_intent(fy, ids, items=[
        {"stock_item_id": ids["Z"], "qty": "1", "rate": "250"}])).json()[
        "preview"]
    assert _lines(p) == [("Local Co", "party", "250.00", "0.00"),
                         ("Sales exempted", "nominal", "0.00", "250.00")]
    r = client.post("/api/v1/entries", json=_intent(fy, ids, items=[
        {"stock_item_id": ids["Z"], "qty": "1", "rate": "250"}]))
    assert r.status_code == 201, r.text
    amount_only = {"type": "sales", "fy_id": fy, "date": "2026-04-30",
                   "party_ledger_id": ids["intra"], "taxable_value": "100.00",
                   "gst_rate": "18"}
    q = client.post("/api/v1/entries/preview", json=amount_only).json()[
        "preview"]
    assert (q["items"], q["stock_checks"]) == ([], [])


@pytest.mark.parametrize("items,extra,msg", [
    ([{"qty": "1.0005", "rate": "1"}], {}, "3 decimal"),
    ([{"qty": "1", "rate": "1.00001"}], {}, "4 decimal"),
    ([{"qty": "999999999999999", "rate": "99999999999999"}], {}, "too large"),
    ([{"qty": "1e16", "rate": "1"}], {}, "too large"),
    ([{"qty": "0", "rate": "1"}], {}, "greater than 0"),
    ([{"qty": "1", "rate": "0"}], {}, "greater than 0"),
    ([{"qty": "1", "rate": "1", "gst_rate": "7"}], {}, "gst_rate"),
    ([{"qty": "1", "rate": "1", "hsn": "1"}], {}, "unknown"),
    ([], {}, "1 to 100"),
    ([{"qty": "1", "rate": "1"}] * 101, {}, "1 to 100"),
    ([{"qty": "1", "rate": "1"}], {"taxable_value": "1.00"},
     "Send either items or taxable value, not both"),
    ([{"qty": "1", "rate": "1"}], {"gst_rate": "18"},
     "Send either items or taxable value, not both"),
])
def test_item_422s(books, items, extra, msg):
    client, fy, ids = books
    for x in items:
        x.setdefault("stock_item_id", ids["A"])
    r = client.post("/api/v1/entries/preview",
                    json=_intent(fy, ids, items=items, **extra))
    assert r.status_code == 422, r.text
    assert msg in r.json()["detail"]


def test_other_company_item_is_404(books):
    client, fy, ids = books
    _org_company(client, gstin="29BBBBB0000B1Z5")
    fy_b = _create_fy(client)
    cust = _ledger(client, {"kind": "customer", "name": "B cust",
                            "state_code": "29"})
    r = client.post("/api/v1/entries/preview", json={
        "type": "sales", "fy_id": fy_b, "date": "2026-04-30",
        "party_ledger_id": cust, "items": [
            {"stock_item_id": ids["A"], "qty": "1", "rate": "1"}]})
    assert r.status_code == 404, r.text


def test_total_overflow_is_422(books):
    client, fy, ids = books
    big = {"stock_item_id": ids["A"], "qty": "999999999", "rate": "9999999"}
    r = client.post("/api/v1/entries/preview",
                    json=_intent(fy, ids, items=[big] * 2))
    assert r.status_code == 422 and "too large" in r.json()["detail"]
