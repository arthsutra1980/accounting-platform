"""Plan 0018 A3 — GST identity on sales/purchase vouchers over the API:
contract A-C1…A-C5 (preview ``gst`` / ``gst_warnings``, draft edit, post refusals,
duplicate guard, derivation at post, payload keys, day book / list filter).

Company A is in Maharashtra (27). The registered supplier is in Karnataka (29,
GSTIN_B → IGST); the unregistered one has no GSTIN."""
from __future__ import annotations

from test_accounting_api import _create_fy, _org_company  # noqa: F401
from test_entries_api import _books, _ledger, _purchase, _sales

GSTIN_B = "29BBBBB0000B1ZP"          # a valid GSTIN, Karnataka
GST_KEYS = {"party_invoice_no", "party_invoice_date", "external_invoice_no",
            "place_of_supply", "party_gstin", "gst_detail_status", "gst_lines",
            "invoice_no"}
GST_LINE_KEYS = {"line_no", "hsn_sac", "gst_rate", "taxable_value", "igst",
                 "cgst", "sgst", "cess", "qty", "uqc"}


def _setup(client):
    org_id, company_id, fy, ids = _books(client)
    ids["reg"] = _ledger(client, {"kind": "supplier", "name": "Reg Supplier",
                                  "gstin": GSTIN_B, "state_code": "29"})
    return fy, ids


def _purchase_reg(fy, ids, **kw):
    body = {"type": "purchase", "fy_id": fy, "date": "2026-05-02",
            "party_ledger_id": ids["reg"], "taxable_value": "1000.00",
            "gst_rate": "18", "place_of_supply": "auto"}
    body.update(kw)
    return body


def _preview(client, body):
    r = client.post("/api/v1/entries/preview", json=body)
    assert r.status_code == 200, r.text
    return r.json()["preview"]


def _create(client, body):
    r = client.post("/api/v1/entries", json=body)
    assert r.status_code == 201, r.text
    return r.json()["voucher"]


def _post(client, vid):
    return client.post(f"/api/v1/vouchers/{vid}/post")


def test_preview_gst_block_and_warnings(client):
    fy, ids = _setup(client)
    p = _preview(client, _purchase_reg(fy, ids))
    assert p["gst"] == {
        "place_of_supply": "27", "place_of_supply_name": "Maharashtra",
        "party_gstin": GSTIN_B, "reverse_charge": False,
        "lines": [{"line_no": 1, "hsn_sac": None, "gst_rate": "18",
                   "taxable_value": "1000.00", "igst": "180.00",
                   "cgst": "0.00", "sgst": "0.00", "cess": "0.00",
                   "qty": None, "uqc": None}]}
    assert set(p["gst"]["lines"][0]) == GST_LINE_KEYS
    assert p["gst_warnings"] == ["Supplier invoice no. is required to post",
                                 "Supplier invoice date is required to post"]
    ok = _preview(client, _purchase_reg(
        fy, ids, party_invoice_no=" AT/001 ", party_invoice_date="2026-05-01"))
    assert ok["gst_warnings"] == []
    # unregistered supplier: nothing required; receipts carry no gst block
    assert _preview(client, _purchase(fy, ids))["gst_warnings"] == []
    rcpt = _preview(client, {"type": "receipt", "fy_id": fy, "date": "2026-05-10",
                             "party_ledger_id": ids["customer"],
                             "amount": "5.00", "cash_bank_ledger_id": ids["bank"]})
    assert rcpt["gst"] is None and rcpt["gst_warnings"] == []


def test_preview_sales_place_is_customer_state(client):
    fy, ids = _setup(client)
    p = _preview(client, _sales(fy, ids, external_invoice_no="EXT-9"))
    assert p["gst"]["place_of_supply"] == "29"
    assert p["gst"]["place_of_supply_name"] == "Karnataka"
    assert p["gst_warnings"] == []


def test_field_validation_422(client):
    fy, ids = _setup(client)
    for bad in ({"party_invoice_no": "X" * 33},
                {"party_invoice_no": "ab\x07c"},
                {"party_invoice_no": 5},
                {"party_invoice_date": "2026-05-03"},      # after entry date
                {"party_invoice_date": "03-05-2026"}):
        r = client.post("/api/v1/entries/preview",
                        json=_purchase_reg(fy, ids, **bad))
        assert r.status_code == 422 and isinstance(r.json()["detail"], str), bad
    # ignored for the other type: no error, no effect
    p = _preview(client, _sales(fy, ids, party_invoice_no="X" * 99))
    assert p["gst"]["place_of_supply"] == "29"


def test_draft_payload_edit_and_post_refusal(client):
    fy, ids = _setup(client)
    v = _create(client, _purchase_reg(fy, ids))
    assert GST_KEYS <= set(v)
    assert v["gst_detail_status"] == "incomplete" and v["invoice_no"] is None
    assert v["place_of_supply"] == "27" and v["party_gstin"] == GSTIN_B
    assert [set(x) for x in v["gst_lines"]] == [GST_LINE_KEYS]
    r = _post(client, v["id"])
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "Enter the supplier's invoice no. and date before posting")
    # edit the draft (A-C2)
    r = client.put(f"/api/v1/vouchers/{v['id']}", json={
        "party_invoice_no": "AT/001", "party_invoice_date": "2026-05-01"})
    assert r.status_code == 200, r.text
    e = r.json()["voucher"]
    assert (e["party_invoice_no"], e["party_invoice_date"],
            e["invoice_no"], e["gst_detail_status"]) == (
        "AT/001", "2026-05-01", "AT/001", "complete")
    bad = client.put(f"/api/v1/vouchers/{v['id']}",
                     json={"party_invoice_date": "2026-06-01"})
    assert bad.status_code == 422
    posted = _post(client, v["id"])
    assert posted.status_code == 200, posted.text
    pv = posted.json()["voucher"]
    assert pv["status"] == "posted" and pv["gst_detail_status"] == "complete"
    assert pv["invoice_no"] == "AT/001" and pv["number"]
    assert pv["gst_lines"][0]["igst"] == "180.00"
    # a posted voucher stays 409 on edit
    assert client.put(f"/api/v1/vouchers/{v['id']}",
                      json={"party_invoice_no": "Z"}).status_code == 409
    # clearing with "" on a draft
    d = _create(client, _purchase_reg(fy, ids, party_invoice_no="Q1",
                                      party_invoice_date="2026-05-01"))
    c = client.put(f"/api/v1/vouchers/{d['id']}", json={"party_invoice_no": ""})
    assert c.json()["voucher"]["party_invoice_no"] is None
    assert c.json()["voucher"]["gst_detail_status"] == "incomplete"


def test_unregistered_supplier_posts_without_invoice_no(client):
    fy, ids = _setup(client)
    v = _create(client, _purchase(fy, ids))
    assert v["gst_detail_status"] == "complete"
    assert v["party_gstin"] is None
    r = _post(client, v["id"])
    assert r.status_code == 200, r.text
    assert r.json()["voucher"]["gst_detail_status"] == "complete"


def test_duplicate_supplier_invoice_refused_normalised(client):
    fy, ids = _setup(client)
    first = _create(client, _purchase_reg(
        fy, ids, party_invoice_no="AT/001", party_invoice_date="2026-05-01"))
    dup_draft = _create(client, _purchase_reg(
        fy, ids, party_invoice_no="at-001 ", party_invoice_date="2026-05-01"))
    # drafts warn only — before the first is posted there is nothing to warn
    assert _preview(client, _purchase_reg(
        fy, ids, party_invoice_no="at-001",
        party_invoice_date="2026-05-01"))["gst_warnings"] == []
    first_posted = _post(client, first["id"]).json()["voucher"]
    warn = _preview(client, _purchase_reg(
        fy, ids, party_invoice_no="at 001",
        party_invoice_date="2026-05-01"))["gst_warnings"]
    assert warn == [f"A posted purchase from this supplier already has "
                    f"invoice no. AT/001 ({first_posted['number']})"]
    r = _post(client, dup_draft["id"])
    assert r.status_code == 409
    assert r.json()["detail"] == (
        f"Supplier invoice at-001 from {GSTIN_B} is already posted as "
        f"{first_posted['number']}")
    # a different invoice no. posts fine; cancelling the first frees its number
    other = _create(client, _purchase_reg(
        fy, ids, party_invoice_no="AT/002", party_invoice_date="2026-05-01"))
    assert _post(client, other["id"]).status_code == 200
    c = client.post(f"/api/v1/vouchers/{first['id']}/cancel",
                    json={"reason": "wrong"})
    assert c.status_code == 200, c.text
    assert _post(client, dup_draft["id"]).status_code == 200


def test_raw_line_draft_gets_gst_lines_at_post(client):
    fy, ids = _setup(client)
    led = {x["name"]: x["id"] for x in client.get(
        "/api/v1/ledgers").json()["ledgers"]}
    vt = next(x for x in client.get("/api/v1/voucher-types").json()[
        "voucher_types"] if x["code"] == "PURCHASE")
    # make the nominal exist through a throw-away entry
    seed = _create(client, _purchase(fy, ids))
    led = {x["name"]: x["id"] for x in client.get(
        "/api/v1/ledgers").json()["ledgers"]}
    body = {"fy_id": fy, "voucher_type_id": vt["id"], "date": "2026-05-03",
            "lines": [
                {"ledger_id": led["Purchase GST 18%"], "debit": "1000.00"},
                {"ledger_id": led["Input CGST"], "debit": "90.00"},
                {"ledger_id": led["Input SGST"], "debit": "90.00"},
                {"ledger_id": ids["supplier"], "credit": "1180.00"}]}
    r = client.post("/api/v1/vouchers", json=body)
    assert r.status_code == 201, r.text
    v = r.json()["voucher"]
    assert v["gst_detail_status"] == "incomplete" and v["gst_lines"] == []
    p = _post(client, v["id"])
    assert p.status_code == 200, p.text
    pv = p.json()["voucher"]
    assert pv["gst_detail_status"] == "complete" and pv["place_of_supply"] == "27"
    assert [(x["gst_rate"], x["taxable_value"], x["cgst"], x["sgst"],
             x["igst"]) for x in pv["gst_lines"]] == [
        ("18", "1000.00", "90.00", "90.00", "0.00")]
    assert seed["id"] != pv["id"]


def test_raw_line_draft_not_derivable_is_incomplete_but_posts(client):
    fy, ids = _setup(client)
    jr = next(x for x in client.get("/api/v1/voucher-types").json()[
        "voucher_types"] if x["code"] == "SALES")
    led = {x["name"]: x["id"] for x in client.get(
        "/api/v1/ledgers").json()["ledgers"]}
    body = {"fy_id": fy, "voucher_type_id": jr["id"], "date": "2026-05-03",
            "lines": [{"ledger_id": ids["customer"], "debit": "100.00"},
                      {"ledger_id": led["Rent"], "credit": "100.00"}]}
    v = client.post("/api/v1/vouchers", json=body).json()["voucher"]
    p = _post(client, v["id"])
    assert p.status_code == 200, p.text
    assert p.json()["voucher"]["gst_detail_status"] == "incomplete"
    assert p.json()["voucher"]["gst_lines"] == []


def test_sales_invoice_no_and_list_filter_and_day_book(client):
    fy, ids = _setup(client)
    s1 = _create(client, _sales(fy, ids, external_invoice_no="EXT/77"))
    s2 = _create(client, _sales(fy, ids))
    assert s1["invoice_no"] == "EXT/77" and s2["invoice_no"] is None
    p1 = _post(client, s1["id"]).json()["voucher"]
    p2 = _post(client, s2["id"]).json()["voucher"]
    assert p1["invoice_no"] == "EXT/77" and p2["invoice_no"] == p2["number"]
    pur = _create(client, _purchase_reg(fy, ids, party_invoice_no="SUP-5/A",
                                        party_invoice_date="2026-05-01"))
    pp = _post(client, pur["id"]).json()["voucher"]

    def ids_of(q):
        r = client.get("/api/v1/vouchers", params={"invoice_no": q})
        assert r.status_code == 200
        return {x["id"] for x in r.json()["vouchers"]}
    assert ids_of("ext 77") == {s1["id"]}
    assert ids_of("sup5a") == {pur["id"]}
    assert ids_of("SUP-5") == {pur["id"]}
    assert ids_of(p2["number"]) == {s2["id"]}      # sales: our number is the no.
    assert ids_of(pp["number"]) == set()           # purchase: not our number
    assert ids_of("nomatch") == set()
    assert len(client.get("/api/v1/vouchers").json()["vouchers"]) == 3

    book = client.get("/api/v1/reports/day-book",
                      params={"fy_id": fy}).json()["day_book"]["vouchers"]
    by_id = {x["id"]: x for x in book}
    assert by_id[s1["id"]]["invoice_no"] == "EXT/77"
    assert by_id[s2["id"]]["invoice_no"] == p2["number"]
    assert by_id[pur["id"]]["invoice_no"] == "SUP-5/A"
    assert by_id[pur["id"]]["party_gstin"] == GSTIN_B
    assert by_id[s1["id"]]["party_gstin"] is None
