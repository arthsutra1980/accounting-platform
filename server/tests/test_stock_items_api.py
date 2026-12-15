"""Plan 0012 BE4 — items API (S1–S4) + opening stock (S6) over HTTP.

Clash 409 on case / space / unicode variants; unit + delete locks; 403 without
the permission; 409 when not editable; an unchanged PUT posts nothing; two
concurrent PUTs serialise (both applied, in order); stock turned off → 409;
audits written.
"""
from __future__ import annotations

import threading
import time

from sqlalchemy import text

from app.services import opening_balances as ob

from test_accounting_api import (_create_fy, _ledgers_by_code, _new_client,
                                 _org_company, _signin)

S1_ITEM_KEYS = {"id", "name", "unit", "group_id", "group_name",  # 0015
                 "hsn_sac", "gst_rate", "reorder_level",
                "open_qty", "open_value", "pur_qty", "pur_value", "sold_qty",
                "close_qty", "avg_cost", "close_value", "status",
                "can_edit_unit", "can_delete",
    "cess_rate"}  # plan 0018 E3


def _books(client):
    org_id, company_id = _org_company(client)
    fy = _create_fy(client)
    return org_id, company_id, fy


def _item(client, **kw):
    body = {"name": "LED Monitor 24in", "gst_rate": "18", "unit": "NOS",
            "hsn_sac": "8528"}
    body.update(kw)
    r = client.post("/api/v1/stock-items", json=body)
    assert r.status_code == 201, r.text
    return r.json()["item"]


def _audits(engine, company_id, action):
    with engine.begin() as c:
        c.execute(text("SELECT set_config('app.current_company_id', :c, true)"),
                  {"c": str(company_id)})
        c.execute(text(
            "SELECT set_config('app.current_org_id', (SELECT org_id::text FROM "
            "companies WHERE id = :c), true)"), {"c": str(company_id)})
        return c.execute(text(
            "SELECT before_json, after_json FROM audit_logs WHERE action = :a "
            "ORDER BY created_at"), {"a": action}).all()


def test_crud_and_shapes(client, engine):
    _o, company_id, fy = _books(client)
    it = _item(client, reorder_level="5")
    assert set(it) == S1_ITEM_KEYS
    assert (it["gst_rate"], it["reorder_level"], it["close_qty"],
            it["avg_cost"], it["status"], it["can_delete"]) == (
        "18", "5.000", "0.000", None, "low", True)
    s1 = client.get("/api/v1/stock-items").json()["stock"]
    assert set(s1) == {"fy_id", "fy_label", "as_of", "units", "items",
                       "totals", "negative_count"}
    assert s1["fy_id"] == fy and s1["units"][0] == "NOS"
    assert s1["as_of"] == "2026-12-02" or s1["as_of"].startswith("20")
    r = client.patch(f"/api/v1/stock-items/{it['id']}",
                     json={"gst_rate": "0.25", "unit": "BOX",
                           "name": " LED  Monitor 24in "})
    assert r.status_code == 200, r.text
    assert (r.json()["item"]["gst_rate"], r.json()["item"]["unit"]) == (
        "0.25", "BOX")
    # no-op PATCH → 200, no audit
    before = len(_audits(engine, company_id, "stock_item.update"))
    assert client.patch(f"/api/v1/stock-items/{it['id']}",
                        json={"gst_rate": "0.250"}).status_code == 200
    assert len(_audits(engine, company_id, "stock_item.update")) == before == 1
    assert client.delete(f"/api/v1/stock-items/{it['id']}").status_code == 204
    assert client.get("/api/v1/stock-items").json()["stock"]["items"] == []
    assert [len(_audits(engine, company_id, a)) for a in (
        "stock_item.create", "stock_item.delete")] == [1, 1]


def test_name_clash_variants(client):
    _books(client)
    _item(client)
    for name in ("led monitor 24IN", "  LED   Monitor\t24in ",
                 "‮LED Monitor 24in", "LED​ Monitor 24in"):
        r = client.post("/api/v1/stock-items",
                        json={"name": name, "gst_rate": "18"})
        assert r.status_code == 409, name
        assert r.json()["detail"] == \
            'A stock item named "LED Monitor 24in" already exists'
    other = _item(client, name="Keyboard")
    r = client.patch(f"/api/v1/stock-items/{other['id']}",
                     json={"name": "LED MONITOR 24IN"})
    assert r.status_code == 409


def test_422s(client):
    _books(client)
    for body in ({"name": "A"}, {"name": "A", "gst_rate": "17"},
                 {"name": "A", "gst_rate": "18", "unit": "XYZ"},
                 {"name": "A", "gst_rate": "18", "hsn_sac": "123"},
                 {"name": "x" * 121, "gst_rate": "18"},
                 {"name": "A", "gst_rate": "18", "bogus": 1},
                 {"name": "A", "gst_rate": "18", "reorder_level": "1e20"},
                 {"name": "A", "gst_rate": 18.0}, {"name": " ", "gst_rate": "5"},
                 ["not", "an", "object"]):
        r = client.post("/api/v1/stock-items", json=body)
        assert r.status_code == 422, (body, r.text)
        assert isinstance(r.json()["detail"], str)
    assert _item(client, name="x" * 120)["name"] == "x" * 120


def test_other_company_ids_are_404(client):
    _books(client)
    it = _item(client)
    _org_company(client, gstin="29BBBBB0000B1ZP")      # now active: company B
    _create_fy(client)
    for r in (client.patch(f"/api/v1/stock-items/{it['id']}",
                           json={"name": "X"}),
              client.delete(f"/api/v1/stock-items/{it['id']}"),
              client.get(f"/api/v1/stock-items/{it['id']}/movements"),
              client.get("/api/v1/stock-items/not-a-uuid/movements"),
              client.put("/api/v1/stock/opening", json={"lines": [
                  {"stock_item_id": it["id"], "qty": "1", "value": "1"}]})):
        assert r.status_code == 404, r.text


def test_opening_stock_and_unit_delete_locks(client, engine):
    _o, company_id, fy = _books(client)
    it = _item(client)
    pen = _item(client, name="Pen", gst_rate="12", unit="PCS")
    g = client.get("/api/v1/stock/opening").json()["opening_stock"]
    assert (g["fy_id"], g["editable"], g["lines"], g["total_value"]) == (
        fy, True, [], "0.00")
    r = client.put("/api/v1/stock/opening", json={"lines": [
        {"stock_item_id": it["id"], "qty": "10", "value": "90000.00"},
        {"stock_item_id": pen["id"], "qty": "3", "value": "100.00"}]})
    assert r.status_code == 200, r.text
    os_ = r.json()["opening_stock"]
    assert os_["total_value"] == "90100.00"
    assert {(x["name"], x["qty"], x["value"], x["rate"], x["unit"])
            for x in os_["lines"]} == {
        ("LED Monitor 24in", "10.000", "90000.00", "9000.0000", "NOS"),
        ("Pen", "3.000", "100.00", "33.3333", "PCS")}
    # K7 shows Stock-in-Hand as a stock_items line; the gap goes to Difference
    k7 = client.get(f"/api/v1/financial-years/{fy}/opening-balances").json()[
        "opening"]
    sih = [x for x in k7["lines"] if x["source"] == "stock_items"]
    assert [(x["ledger_name"], x["kind"], x["debit"]) for x in sih] == [
        ("Stock-in-Hand", "stock", "90100.00")]
    assert k7["difference"]["credit"] == "90100.00"
    opening_id = k7["voucher_id"]
    # S1 picks the opening up
    row = next(x for x in client.get("/api/v1/stock-items").json()["stock"][
        "items"] if x["name"] == "LED Monitor 24in")
    assert (row["open_qty"], row["close_value"], row["can_edit_unit"],
            row["can_delete"]) == ("10.000", "90000.00", False, False)
    # unchanged PUT → no re-post (same voucher), no audit
    n = len(_audits(engine, company_id, "opening.set"))
    assert client.put("/api/v1/stock/opening", json={"lines": [
        {"stock_item_id": pen["id"], "qty": "3.000", "value": "100"},
        {"stock_item_id": it["id"], "qty": "10", "value": "90000"}]}
    ).status_code == 200
    k7b = client.get(f"/api/v1/financial-years/{fy}/opening-balances").json()
    assert k7b["opening"]["voucher_id"] == opening_id
    assert len(_audits(engine, company_id, "opening.set")) == n == 1
    after = _audits(engine, company_id, "opening.set")[0][1]
    assert len(after["items"]) == 2
    # a used item: unit change and delete refused
    r = client.patch(f"/api/v1/stock-items/{it['id']}", json={"unit": "BOX"})
    assert (r.status_code, r.json()["detail"]) == (
        409, "Unit can't change after the item is used")
    r = client.delete(f"/api/v1/stock-items/{it['id']}")
    assert (r.status_code, r.json()["detail"]) == (
        409, '"LED Monitor 24in" is used in vouchers')
    # name / reorder still editable
    assert client.patch(f"/api/v1/stock-items/{it['id']}",
                        json={"name": "LED Monitor 24 inch",
                              "reorder_level": "2"}).status_code == 200

    # K8 refuses Stock-in-Hand and keeps the item lines on a ledger edit
    led = _ledgers_by_code(client)
    r = client.put(f"/api/v1/financial-years/{fy}/opening-balances", json={
        "lines": [{"ledger_id": led["STOCK_IN_HAND"], "debit": "5.00"}]})
    assert (r.status_code, r.json()["detail"]) == (
        422, "Opening stock comes from stock items")
    r = client.put(f"/api/v1/financial-years/{fy}/opening-balances", json={
        "lines": [{"ledger_id": led["CAPITAL"], "credit": "90100.00"}]})
    assert r.status_code == 200, r.text
    assert r.json()["opening"]["difference"]["credit"] == "0.00"
    g = client.get("/api/v1/stock/opening").json()["opening_stock"]
    assert g["total_value"] == "90100.00" and len(g["lines"]) == 2
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy}).json()[
        "trial_balance"]
    assert tb["balanced"] is True

    # remove all → Stock-in-Hand gone, capital alone → difference Dr
    r = client.put("/api/v1/stock/opening", json={"lines": []})
    assert r.status_code == 200 and r.json()["opening_stock"]["lines"] == []
    k7 = client.get(f"/api/v1/financial-years/{fy}/opening-balances").json()[
        "opening"]
    assert not [x for x in k7["lines"] if x["source"] == "stock_items"]
    assert k7["difference"]["debit"] == "90100.00"
    # its stock rows stay in the journal → still "used", never deletable
    assert client.delete(f"/api/v1/stock-items/{pen['id']}").status_code == 409


def test_opening_stock_input_rules(client):
    _books(client)
    it = _item(client)
    for body in ({"lines": [{"stock_item_id": it["id"], "qty": "0",
                             "value": "1"}]},
                 {"lines": [{"stock_item_id": it["id"], "qty": "1",
                             "value": "-1"}]},
                 {"lines": [{"stock_item_id": it["id"], "qty": "1",
                             "value": "1"}] * 2},
                 {"lines": [{"stock_item_id": it["id"], "qty": "1",
                             "value": "1", "rate": "1"}]},
                 {"lines": "x"}, {"rows": []}):
        r = client.put("/api/v1/stock/opening", json=body)
        assert r.status_code == 422, (body, r.text)


def test_not_editable_and_permissions(client):
    org_id, company_id, fy = _books(client)
    it = _item(client)
    assert client.post(f"/api/v1/financial-years/{fy}/periods/1/lock",
                       json={}).status_code == 200
    r = client.put("/api/v1/stock/opening", json={"lines": [
        {"stock_item_id": it["id"], "qty": "1", "value": "1"}]})
    assert r.status_code == 409 and "is locked" in r.json()["detail"]
    g = client.get("/api/v1/stock/opening").json()["opening_stock"]
    assert g["editable"] is False and "locked" in g["reason_not_editable"]

    for role, write, opening in (("data_entry_operator", 201, 403),
                                 ("accountant", 201, 403),
                                 ("auditor", 403, 403)):
        client.post(f"/api/v1/orgs/{org_id}/invitations",
                    json={"email": f"{role}@x.com",
                          "grants": [{"company_id": company_id,
                                      "role": role}]})
        w = _new_client(client)
        _signin(w, role, f"{role}@x.com")
        assert w.get("/api/v1/stock-items").status_code == 200, role
        assert w.get("/api/v1/stock/opening").status_code == 200, role
        r = w.post("/api/v1/stock-items",
                   json={"name": f"By {role}", "gst_rate": "5"})
        assert r.status_code == write, (role, r.text)
        assert w.put("/api/v1/stock/opening",
                     json={"lines": []}).status_code == opening, role


def test_stock_disabled_refuses_create(client, engine):
    _o, company_id, _fy = _books(client)
    it = _item(client)
    with engine.begin() as c:
        c.execute(text("UPDATE companies SET stock_enabled = false "
                       "WHERE id = :c"), {"c": company_id})
    r = client.post("/api/v1/stock-items", json={"name": "B", "gst_rate": "5"})
    assert (r.status_code, r.json()["detail"]) == (
        409, "Stock is turned off for this company")
    # existing items still listed and valued
    assert [x["id"] for x in client.get("/api/v1/stock-items").json()[
        "stock"]["items"]] == [it["id"]]


def test_concurrent_puts_serialise(client, monkeypatch):
    _books(client)
    a = _item(client)
    b = _item(client, name="Pen")
    other = _new_client(client)
    other.cookies = client.cookies
    real = ob.repost

    def slow(*args, **kw):
        time.sleep(0.4)
        return real(*args, **kw)
    monkeypatch.setattr(ob, "repost", slow)
    bodies = [{"lines": [{"stock_item_id": a["id"], "qty": "1",
                          "value": "10.00"}]},
              {"lines": [{"stock_item_id": b["id"], "qty": "2",
                          "value": "20.00"}]}]
    results = [None, None]

    def go(i, c):
        if i:
            time.sleep(0.1)
        results[i] = c.put("/api/v1/stock/opening", json=bodies[i])
    ts = [threading.Thread(target=go, args=(i, c))
          for i, c in enumerate((client, other))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert [r.status_code for r in results] == [200, 200], [
        r.text for r in results]
    g = client.get("/api/v1/stock/opening").json()["opening_stock"]
    assert [(x["name"], x["qty"]) for x in g["lines"]] == [("Pen", "2.000")]
    # exactly one live opening; the first one's was cancelled by the second
    vs = client.get("/api/v1/vouchers").json()["vouchers"]
    ob_type = {t["id"] for t in client.get("/api/v1/voucher-types").json()[
        "voucher_types"] if t["code"] == "OPENING_BALANCE"}
    openings = [v for v in vs if v["voucher_type_id"] in ob_type]
    assert sum(1 for v in openings if v["status"] == "posted"
               and v["cancelled_by_voucher_id"] is None
               and not any(o["cancelled_by_voucher_id"] == v["id"]
                           for o in openings)) == 1
    assert sum(1 for v in openings if v["status"] == "cancelled") == 1
