"""Plan 0018 E1 — inward reverse charge over the API (contract E-C1…E-C7).

Company in Maharashtra (27). Suppliers: GTA Movers (27, unregistered,
``reverse_charge_default``), Advocate (29, unregistered), Reg Supplier (29,
GSTIN). One month (May 2026):

  S0001 Reg Intra (27)       20,000 @18  CGST 1,800 / SGST 1,800
  P0001 Reg Supplier RS/1    10,000 @18  IGST 1,800           forward
  P0002 GTA Movers           10,000 @5   CGST 250 / SGST 250  RCM (default)
  P0003 Advocate             4,000 @18   IGST 720             RCM (sent)
  DN0001 against P0003       1,000 @18   IGST 180             RCM (follows)
  DN0002 against P0001         500 @18   IGST 90              forward

3.1(d): 13,000; IGST 720 − 180 = 540; CGST = SGST = 250 — also 4(a3).
4(a5): IGST 1,800 − 90 = 1,710. net: IGST 2,250, CGST 250, SGST 250.
6.1: CGST 1,800 paid by IGST credit; SGST 1,800 → IGST 450 + SGST 250, 1,100
cash; CGST credit 250 carried forward; RCM tax (540 / 250 / 250) in cash.
"""
from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from test_accounting_api import (_create_fy, _new_client,  # noqa: F401
                                 _org_company)
from test_credit_notes_api import _create, _entry, _post, _preview
from test_entries_api import _ledger

GSTIN_CO = "27AAAAA0000A1Z5"
REG_INTRA = "27CCCCC3333C1Z2"
REG_SUPPLIER = "29BBBBB0000B1ZP"
MAY = "2026-05"
RCM_CODES = {"INPUT_CGST_RCM", "INPUT_SGST_RCM", "OUTPUT_CGST_RCM",
             "OUTPUT_SGST_RCM"}


def _ledgers(client):
    return client.get("/api/v1/ledgers").json()["ledgers"]


def _setup(client):
    _org_company(client, gstin=GSTIN_CO)
    fy = _create_fy(client)
    ids = {"reg_intra": _ledger(client, {"kind": "customer",
                                         "name": "Reg Intra",
                                         "gstin": REG_INTRA}),
           "reg_sup": _ledger(client, {"kind": "supplier",
                                       "name": "Reg Supplier",
                                       "gstin": REG_SUPPLIER}),
           "gta": _ledger(client, {"kind": "supplier", "name": "GTA Movers",
                                   "state_code": "27",
                                   "reverse_charge_default": True}),
           "advocate": _ledger(client, {"kind": "supplier",
                                        "name": "Advocate",
                                        "state_code": "29"})}
    return fy, ids


def _money(client, fy, ids, type_, party, taxable, rate="18",
           day="2026-05-02", **kw):
    return _post(client, _create(client, _entry(
        fy, ids, type_, party, taxable_value=taxable, gst_rate=rate,
        date=day, **kw))["id"])


# --- masters (E-C4) ------------------------------------------------------------------
def test_ledger_and_party_reverse_charge_default(client):
    fy, ids = _setup(client)
    by_id = {x["id"]: x for x in _ledgers(client)}
    assert by_id[ids["gta"]]["reverse_charge_default"] is True
    assert by_id[ids["advocate"]]["reverse_charge_default"] is False
    # ignored for customers
    cust = _ledger(client, {"kind": "customer", "name": "Buyer",
                            "state_code": "27",
                            "reverse_charge_default": True})
    assert {x["id"]: x for x in _ledgers(client)}[cust][
        "reverse_charge_default"] is False
    r = client.post("/api/v1/ledgers", json={
        "kind": "supplier", "name": "Bad", "state_code": "27",
        "reverse_charge_default": "yes"})
    assert r.status_code == 422
    assert r.json()["detail"] == "reverse_charge_default must be true or false"

    # parties: create, read, patch
    r = client.post("/api/v1/parties", json={
        "party_type": "supplier", "name": "Legal Eagle", "state_code": "27",
        "reverse_charge_default": True})
    assert r.status_code == 201, r.text
    row = r.json()["party"]
    assert row["reverse_charge_default"] is True
    suppliers = client.get("/api/v1/parties").json()["parties"]["suppliers"]
    assert {x["name"]: x["reverse_charge_default"] for x in suppliers}[
        "Legal Eagle"] is True
    r = client.patch(f"/api/v1/parties/{row['party_id']}",
                     json={"reverse_charge_default": False})
    assert r.status_code == 200, r.text
    assert r.json()["party"]["reverse_charge_default"] is False
    r = client.patch(f"/api/v1/parties/{row['party_id']}",
                     json={"reverse_charge_default": 1})
    assert r.status_code == 422
    r = client.post("/api/v1/parties", json={
        "party_type": "customer", "name": "Cust RC", "state_code": "27",
        "reverse_charge_default": True})
    assert r.status_code == 201
    assert r.json()["party"]["reverse_charge_default"] is False


# --- entries (E-C3) ------------------------------------------------------------------
def test_gta_purchase_preview_create_post_and_tb(client):
    fy, ids = _setup(client)
    body = _entry(fy, ids, "purchase", "gta", taxable_value="10000.00",
                  gst_rate="5")
    p = _preview(client, body)
    assert p["tax"]["reverse_charge"] is True
    assert p["gst"]["reverse_charge"] is True
    assert p["tax"]["invoice_total"] == "10000.00"
    assert [(x["ledger_name"], x["debit"], x["credit"], x["will_create"])
            for x in p["lines"]] == [
        ("Purchase GST 5%", "10000.00", "0.00", True),
        ("Input CGST (RCM)", "250.00", "0.00", True),
        ("Input SGST (RCM)", "250.00", "0.00", True),
        ("Output CGST (RCM)", "0.00", "250.00", True),
        ("Output SGST (RCM)", "0.00", "250.00", True),
        ("GTA Movers", "0.00", "10000.00", False)]
    # the preview writes nothing
    assert not RCM_CODES & {x["code"] for x in _ledgers(client)}

    v = _create(client, body)
    assert v["reverse_charge"] is True
    created = {x["code"]: x for x in _ledgers(client)
               if x["code"] in RCM_CODES}
    assert set(created) == RCM_CODES
    assert all(x["is_system"] and x["group_name"] == "Duties & Taxes"
               for x in created.values())
    v = _post(client, v["id"])
    assert v["status"] == "posted" and v["reverse_charge"] is True
    assert [(x["cgst"], x["sgst"]) for x in v["gst_lines"]] == [
        ("250.00", "250.00")]
    detail = client.get(f"/api/v1/vouchers/{v['id']}").json()["voucher"]
    assert detail["reverse_charge"] is True
    listed = client.get("/api/v1/vouchers").json()["vouchers"]
    assert {x["id"]: x["reverse_charge"] for x in listed}[v["id"]] is True

    tb = client.get("/api/v1/trial-balance",
                    params={"fy_id": fy}).json()["trial_balance"]
    assert tb["balanced"] is True
    assert tb["total_debit"] == tb["total_credit"] == "10500.00"

    # a second RCM entry reuses the same ledgers (no will_create)
    p = _preview(client, body)
    assert not any(x["will_create"] for x in p["lines"])


def test_gst_suffix_when_a_user_ledger_holds_the_name(client):
    fy, ids = _setup(client)
    _ledger(client, {"kind": "expense", "name": "Input CGST (RCM)"})
    body = _entry(fy, ids, "purchase", "gta", taxable_value="1000.00",
                  gst_rate="5")
    p = _preview(client, body)
    assert "Input CGST (RCM) (GST)" in [x["ledger_name"] for x in p["lines"]]
    _create(client, body)
    led = next(x for x in _ledgers(client) if x["code"] == "INPUT_CGST_RCM")
    assert led["name"] == "Input CGST (RCM) (GST)"


def test_rcm_flags_and_errors(client):
    fy, ids = _setup(client)
    # explicit false from an RCM supplier → forward + a warning
    p = _preview(client, _entry(fy, ids, "purchase", "gta",
                                taxable_value="1000.00", gst_rate="5",
                                reverse_charge=False))
    assert p["tax"]["reverse_charge"] is False
    assert "this supplier is usually under reverse charge" in \
        p["gst_warnings"]
    # sales: true refused, false fine
    d = _preview(client, _entry(fy, ids, "sales", "reg_intra",
                                taxable_value="100.00", gst_rate="18",
                                reverse_charge=True), expect=422)
    assert d == "reverse charge on sales is not supported"
    _preview(client, _entry(fy, ids, "sales", "reg_intra",
                            taxable_value="100.00", gst_rate="18",
                            reverse_charge=False))
    d = _preview(client, _entry(fy, ids, "purchase", "advocate",
                                taxable_value="100.00", gst_rate="18",
                                reverse_charge="yes"), expect=422)
    assert d == "reverse_charge must be true or false"
    # a debit note follows its invoice
    p3 = _money(client, fy, ids, "purchase", "advocate", "4000.00",
                reverse_charge=True)
    dn = _entry(fy, ids, "debit_note", "advocate", taxable_value="1000.00",
                gst_rate="18", date="2026-05-10", note_reason="price_change",
                against_voucher_id=p3["id"])
    assert _preview(client, dn)["tax"]["reverse_charge"] is True
    d = _preview(client, {**dn, "reverse_charge": False}, expect=422)
    assert d == "a debit note follows its invoice's reverse charge"
    d = _create(client, {**dn, "reverse_charge": False}, expect=422)
    assert d == "a debit note follows its invoice's reverse charge"


# --- returns (E-C7) ------------------------------------------------------------------
@pytest.fixture()
def books(client):
    fy, ids = _setup(client)
    v = {"s1": _money(client, fy, ids, "sales", "reg_intra", "20000.00"),
         "p1": _money(client, fy, ids, "purchase", "reg_sup", "10000.00",
                      day="2026-05-05", party_invoice_no="RS/1",
                      party_invoice_date="2026-05-04"),
         "p2": _money(client, fy, ids, "purchase", "gta", "10000.00",
                      rate="5", day="2026-05-06"),
         "p3": _money(client, fy, ids, "purchase", "advocate", "4000.00",
                      day="2026-05-07", reverse_charge=True)}
    v["dn1"] = _money(client, fy, ids, "debit_note", "advocate", "1000.00",
                      day="2026-05-10", against_voucher_id=v["p3"]["id"],
                      note_reason="price_change")
    v["dn2"] = _money(client, fy, ids, "debit_note", "reg_sup", "500.00",
                      day="2026-05-11", against_voucher_id=v["p1"]["id"],
                      note_reason="price_change")
    assert v["dn1"]["reverse_charge"] is True
    assert v["dn2"]["reverse_charge"] is False
    return client, fy, ids, v


def _ok(client, path, **params):
    r = client.get(f"/api/v1/gst/{path}", params=params)
    assert r.status_code == 200, r.text
    return r


def test_gstr3b_mixed_forward_and_rcm(books):
    client, fy, _, _ = books
    b = _ok(client, "gstr3b", period=MAY).json()
    assert b["3_1"]["d"] == {"taxable": "13000.00", "igst": "540.00",
                             "cgst": "250.00", "sgst": "250.00",
                             "cess": "0.00"}
    assert b["3_1"]["a"] == {"taxable": "20000.00", "igst": "0.00",
                             "cgst": "1800.00", "sgst": "1800.00",
                             "cess": "0.00"}
    assert b["4"]["a3"] == {"igst": "540.00", "cgst": "250.00",
                            "sgst": "250.00", "cess": "0.00"}
    assert b["4"]["a5"] == {"igst": "1710.00", "cgst": "0.00",
                            "sgst": "0.00", "cess": "0.00"}
    assert b["4"]["net"] == {"igst": "2250.00", "cgst": "250.00",
                             "sgst": "250.00", "cess": "0.00"}
    heads = {h["head"]: h for h in b["6_1"]["heads"]}
    assert heads["CGST"]["paid_by"] == {"igst": "1800.00", "cgst": "0.00",
                                        "sgst": "0.00", "cess": "0.00"}
    assert heads["CGST"]["cash"] == "0.00"
    assert heads["CGST"]["carry_forward"] == "250.00"
    assert heads["SGST"]["paid_by"] == {"igst": "450.00", "cgst": "0.00",
                                        "sgst": "250.00", "cess": "0.00"}
    assert heads["SGST"]["cash"] == "1100.00"
    assert heads["IGST"]["rcm"] == {"liability": "540.00", "cash": "540.00"}
    assert heads["CGST"]["rcm"] == {"liability": "250.00", "cash": "250.00"}
    assert heads["SGST"]["rcm"] == {"liability": "250.00", "cash": "250.00"}
    assert heads["Cess"]["rcm"] == {"liability": "0.00", "cash": "0.00"}
    # GSTR-1 has no inward supplies
    g1 = _ok(client, "gstr1", period=MAY).json()
    assert [r["invoice_no"] for r in g1["sections"]["b2b"]] == ["S0001"]
    # the books still balance with all the RCM postings
    tb = client.get("/api/v1/trial-balance",
                    params={"fy_id": fy}).json()["trial_balance"]
    assert tb["balanced"] is True


def test_input_register_and_excel(books):
    client = books[0]
    reg = _ok(client, "registers/input", period=MAY).json()
    rows = {r["number"]: r for r in reg["rows"]}
    assert rows["P0002"]["reverse_charge"] is True
    assert rows["P0001"]["reverse_charge"] is False
    assert rows["P0002"]["total"] == "10500.00"    # invoice value as per GST
    assert rows["DN0001"]["reverse_charge"] is True
    out = _ok(client, "registers/output", period=MAY).json()
    assert out["rows"][0]["reverse_charge"] is False

    r = _ok(client, "registers/input.xlsx", period=MAY)
    ws = load_workbook(io.BytesIO(r.content))["Input Register"]
    rows = list(ws.iter_rows(values_only=True))
    col = rows[0].index("Reverse charge")
    assert {r[1]: r[col] for r in rows[1:-1]} == {
        "P0001": "N", "P0002": "Y", "P0003": "Y", "DN0001": "Y",
        "DN0002": "N"}
    r = _ok(client, "gstr3b.xlsx", period=MAY)
    ws = load_workbook(io.BytesIO(r.content))["GSTR-3B"]
    rows = [r for r in ws.iter_rows(values_only=True)]
    a3 = next(r for r in rows
              if r[0] == "(A)(3) Inward supplies liable to reverse charge")
    assert [float(x) for x in a3[1:5]] == [540.0, 250.0, 250.0, 0.0]
    d = next(r for r in rows
             if r[0] == "(d) Inward supplies (liable to reverse charge)")
    assert float(d[1]) == 13000.0
    header = next(r for r in rows if r[0] == "Description")
    sgst = next(r for r in rows if r[0] == "SGST")
    assert float(sgst[header.index("Reverse charge: paid in cash")]) == 250.0


def test_exception_rcm_supplier_booked_forward(books):
    client, fy, ids, _ = books
    _money(client, fy, ids, "purchase", "gta", "100.00", rate="5",
           day="2026-06-02", reverse_charge=False, party_invoice_no="G/9",
           party_invoice_date="2026-06-01")
    exc = _ok(client, "exceptions", period="2026-06").json()
    assert [(e["kind"], e["treatment"]) for e in exc] == [
        ("rcm_supplier_forward_charge", "included")]
    # May's GTA purchase was under RCM: no such exception
    assert "rcm_supplier_forward_charge" not in [
        e["kind"] for e in _ok(client, "exceptions", period=MAY).json()]


# --- reconciliation (E-C7) --------------------------------------------------------------
def test_reconciliation_book_flag_and_rcm_mismatch(books):
    from test_gst_recon_api import _xlsx_bytes
    client = books[0]
    data = _xlsx_bytes([
        [REG_SUPPLIER, "Reg Supplier", "RS/1", "04-05-2026", 11800,
         "27-Maharashtra", "Y", 18, 10000, 1800, 0, 0, 0]])
    r = client.post("/api/v1/gst/recon/runs",
                    data={"period": MAY, "source_kind": "gstr2a"},
                    files={"file": ("2a.xlsx", data, "application/octet-stream")})
    assert r.status_code == 201, r.text
    run = r.json()["run"]
    detail = client.get(f"/api/v1/gst/recon/runs/{run['id']}").json()
    item = next(x for x in detail["results"]["items"]
                if x["portal"] and x["portal"]["doc_no"] == "RS/1")
    assert item["outcome"] == "matched"
    assert item["portal"]["reverse_charge"] is True
    assert item["book"]["reverse_charge"] is False
    assert "rcm_mismatch" in item["flags"]
    flagged = client.get(f"/api/v1/gst/recon/runs/{run['id']}",
                         params={"flag": "rcm_mismatch"}).json()
    assert [x["id"] for x in flagged["results"]["items"]] == [item["id"]]
    # 3B on the reconciliation basis: a5 from the run over non-RCM vouchers
    # (P0001 at 1,800), a3 still from the books
    b = client.get("/api/v1/gst/gstr3b", params={
        "period": MAY, "itc_basis": "reconciliation"}).json()
    assert b["4"]["a5"]["igst"] == "1800.00"
    assert b["4"]["a3"]["igst"] == "540.00"
