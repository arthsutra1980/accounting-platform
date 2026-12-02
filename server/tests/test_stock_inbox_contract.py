"""Plan 0012b BE5 — contract lock (contract_version 1) for T1–T7 and the bridge
error codes: exact key sets, enums, formats, error strings, unknown-key 422s.
A change here is a contract change (stop and propose it in the plan Log).
"""
from __future__ import annotations

import uuid

from test_stock_inbox_api import (DOCS, MAPS, L, T1_STOCK_KEYS, T5_KEYS, clerk,
                                  detail, env, invoice, item, put, send,
                                  t6)

STATUSES = {"matched", "needs_item", "needs_unit", "needs_qty", "not_stock"}
VIAS = {"mapping_party", "mapping", "name", "sac", "disabled", None}
INVOICE_NEW_KEYS = {"party_id", "has_live_draft"}


def test_t1_t2_payload_contract(client):
    env(client)
    item(client)
    doc = send(client, invoice(L("MS Angle 40x40"), L("Mystery"),
                               L("Service", hsn="9983")))
    d = detail(client, doc)
    [inv] = d["invoices"]
    assert INVOICE_NEW_KEYS <= set(inv)
    assert inv["party_id"] is None and inv["has_live_draft"] is False
    for line in inv["items"]:
        st = line["stock"]
        assert set(st) == T1_STOCK_KEYS
        assert st["status"] in STATUSES and st["via"] in VIAS
        assert isinstance(st["can_add_mapping"], bool)
        assert isinstance(st["can_change_mapping"], bool)
    needs = inv["items"][1]["stock"]
    assert needs["status"] == "needs_item" and needs["via"] is None
    assert needs["message"] == "Choose, create or skip a stock item for this line"
    row = next(r for r in client.get(DOCS).json()["documents"]
               if r["id"] == doc)
    assert row["has_new_item"] is True


def test_t3_t4_t5_contract(client):
    org, a, _b = env(client)
    angle = item(client)
    other = item(client, "Bolt", unit="NOS")
    r = put(client, "Angle iron 40mm", angle["id"])
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"mapping", "replaced"}
    assert set(r.json()["mapping"]) == T5_KEYS and r.json()["replaced"] is None
    mid = r.json()["mapping"]["id"]
    # change → replaced carries the row before
    r = put(client, "Angle iron 40mm", other["id"])
    assert r.status_code == 200
    assert set(r.json()["replaced"]) == T5_KEYS
    assert r.json()["replaced"]["stock_item_id"] == angle["id"]
    # all four body keys are required; unknown keys → 422
    body = {"description": "x", "stock_item_id": None, "party_id": None,
            "document_id": None}
    assert client.put(MAPS, json=body).status_code == 200
    for missing in body:
        b = {k: v for k, v in body.items() if k != missing}
        assert client.put(MAPS, json=b).status_code == 422, missing
    assert client.put(MAPS, json={**body, "bogus": 1}).status_code == 422
    # error strings
    r = client.put(MAPS, json={**body, "description": "  "})
    assert (r.status_code, r.json()["detail"]) == (422, "Description is empty")
    assert client.put(MAPS, json={**body, "description": "x" * 501}
                      ).status_code == 422
    assert client.put(MAPS, json={**body, "stock_item_id": str(uuid.uuid4())}
                      ).status_code == 404
    w = clerk(client, org, a)
    r = put(w, "Angle iron 40mm", angle["id"])
    assert (r.status_code, r.json()["detail"]) == (
        403, "Only an accountant can change an existing mapping")
    assert w.delete(f"{MAPS}/{mid}").status_code == 403
    # T5
    r = client.get(MAPS)
    assert r.status_code == 200 and set(r.json()) == {"mappings"}
    assert all(set(m) == T5_KEYS for m in r.json()["mappings"])
    assert all(m["stock_item_id"] is None for m in client.get(
        MAPS + "?not_stock=true").json()["mappings"])
    # T4
    assert client.delete(f"{MAPS}/{mid}").status_code == 204
    assert client.delete(f"{MAPS}/{mid}").status_code == 404


def test_t6_contract(client):
    env(client)
    doc = send(client, invoice(L("MS ANGLE 40 X 40"), L("Odd", gst=17.0)))
    ok = {"description_key": "ms angle 40x40", "party_scoped": False}
    r = t6(client, doc, {**ok, "bogus": 1})
    assert r.status_code == 422
    r = t6(client, doc, {"description_key": "stale"})
    assert (r.status_code, r.json()["detail"]) == (
        409, "The reading changed — refresh and try again")
    r = t6(client, doc, {"description_key": "odd"}, line=1)
    assert (r.status_code, r.json()["detail"]) == (
        422, "Choose a GST rate for this item")
    r = t6(client, doc, {**ok, "party_scoped": True})
    assert (r.status_code, r.json()["detail"]) == (
        422, "This invoice's party doesn't exist yet; map for all parties")
    r = t6(client, doc, ok)
    assert r.status_code == 201, r.text
    out = r.json()
    assert set(out) == {"item", "mapping"} and set(out["mapping"]) == T5_KEYS
    assert {"id", "name", "unit", "hsn_sac", "gst_rate"} <= set(out["item"])
    # name clash → 409, nothing created
    r = t6(client, send(client, invoice(L("MS ANGLE 40 X 40"))),
           {"description_key": "ms angle 40x40", "name": "MS ANGLE 40 X 40"})
    assert r.status_code == 409, r.text


def test_bridge_stock_error_codes_and_messages(client):
    env(client)
    item(client, "Bolt M8", unit="NOS")
    doc = send(client, invoice(L("Bolt M8", unit="KGS"), L("Mystery")))
    [r] = client.post(f"{DOCS}/{doc}/bridge").json()["items"]
    assert set(r) == {"invoice_index", "status", "voucher_id",
                      "voucher_status", "error_code", "message"}
    assert r["status"] == "error" and r["error_code"] == "STOCK_UNRESOLVED"
    assert r["message"] == (
        "Line 1: Invoice says KGS; the item is in NOS — fix the unit on the "
        "line or choose another item; Line 2: needs a stock item")
    bad = L("Bolt M8", unit="NOS", qty=10, rate=5.0, amount=500.0)
    bad.taxable_value = None
    doc = send(client, invoice(bad))
    [r] = client.post(f"{DOCS}/{doc}/bridge").json()["items"]
    assert r["error_code"] == "STOCK_TOTAL_MISMATCH"
    assert r["message"].startswith("Stock lines total ₹")
    assert "but the invoice's purchase lines total ₹" in r["message"]
