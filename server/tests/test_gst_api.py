"""Plan 0018 C3 — the GST page API over real posted vouchers (contract C-C2…C-C8).

Company A is in Maharashtra (27). One month (May 2026), all money-only entries:

  S0001 Reg Intra (27, GSTIN)   10,000 @18  CGST 900 / SGST 900        → b2b
  S0002 Far Buyer (29, unreg.)  90,000 @18  IGST 16,200 (₹1,06,200)    → b2cl
  S0003 Walk-in (27, unreg.)     5,000 @5   CGST 125 / SGST 125        → b2cs 27/5
  S0004 Walk-in                  1,000 @18  then CANCELLED (contra S0005)
  S0006 Walk-in                  1,000 @18  REVERSED 20 May (S0007)    → out
  S0008 Walk-in 25 May           1,000 @18  CGST 90 / SGST 90, reversed
                                 5 Jun (S0009, June)                   → b2cs 27/18
  CN0001 against S0001           1,000 @18  CGST 90 / SGST 90          → cdnr
  CN0002 against S0002           2,000 @18  IGST 360                   → cdnur (B2CL)
  P0001 Reg Supplier (29) RS/1  20,000 @18  IGST 3,600
  DN0001 against P0001           1,000 @18  IGST 180
  P0002 Steel Co (27, unreg.)    no supplier invoice no., 0% 700       → exception

3.1(a): taxable 10,000 + 90,000 + 5,000 + 1,000 − 1,000 − 2,000 = 1,03,000;
IGST 16,200 − 360 = 15,840; CGST = SGST = 900 + 125 + 90 − 90 = 1,025.
4A(5): IGST 3,600 − 180 = 3,420. 6.1: IGST 15,840 − 3,420 = 12,420 cash;
CGST 1,025 and SGST 1,025 in cash.
"""
from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from test_accounting_api import (_create_fy, _new_client,  # noqa: F401
                                 _org_company)
from test_credit_notes_api import _create, _entry, _post
from test_entries_api import _ledger

GSTIN_CO = "27AAAAA0000A1Z5"
REG_INTRA = "27CCCCC3333C1Z2"
REG_INTER = "29DDDDD4444D1ZJ"
REG_SUPPLIER = "29BBBBB0000B1ZP"
MAY = "2026-05"
ROUTES = ("gstr1", "gstr3b", "registers/output", "registers/input",
          "exceptions")


def _money(client, fy, ids, type_, party, taxable, rate="18", day="2026-05-02",
           **kw):
    return _post(client, _create(client, _entry(
        fy, ids, type_, party, taxable_value=taxable, gst_rate=rate,
        date=day, **kw))["id"])


@pytest.fixture()
def books(client):
    _org_company(client, gstin=GSTIN_CO)
    fy = _create_fy(client)
    ids = {"reg_intra": _ledger(client, {"kind": "customer",
                                         "name": "Reg Intra",
                                         "gstin": REG_INTRA}),
           "far": _ledger(client, {"kind": "customer", "name": "Far Buyer",
                                   "state_code": "29"}),
           "walkin": _ledger(client, {"kind": "customer", "name": "Walk-in",
                                      "state_code": "27"}),
           "reg_sup": _ledger(client, {"kind": "supplier",
                                       "name": "Reg Supplier",
                                       "gstin": REG_SUPPLIER}),
           "steel": _ledger(client, {"kind": "supplier", "name": "Steel Co",
                                     "state_code": "27"})}
    v = {}
    v["s1"] = _money(client, fy, ids, "sales", "reg_intra", "10000.00")
    v["s2"] = _money(client, fy, ids, "sales", "far", "90000.00")
    v["s3"] = _money(client, fy, ids, "sales", "walkin", "5000.00", rate="5")
    v["s4"] = _money(client, fy, ids, "sales", "walkin", "1000.00")
    r = client.post(f"/api/v1/vouchers/{v['s4']['id']}/cancel",
                    json={"reason": "typo"})
    assert r.status_code == 200, r.text
    v["s6"] = _money(client, fy, ids, "sales", "walkin", "1000.00")
    r = client.post(f"/api/v1/vouchers/{v['s6']['id']}/reverse",
                    json={"reversal_date": "2026-05-20", "reason": "void"})
    assert r.status_code == 200, r.text
    v["s8"] = _money(client, fy, ids, "sales", "walkin", "1000.00",
                     day="2026-05-25")
    r = client.post(f"/api/v1/vouchers/{v['s8']['id']}/reverse",
                    json={"reversal_date": "2026-06-05", "reason": "void"})
    assert r.status_code == 200, r.text
    v["cn1"] = _money(client, fy, ids, "credit_note", "reg_intra", "1000.00",
                      day="2026-05-10", against_voucher_id=v["s1"]["id"],
                      note_reason="price_change")
    v["cn2"] = _money(client, fy, ids, "credit_note", "far", "2000.00",
                      day="2026-05-11", against_voucher_id=v["s2"]["id"],
                      note_reason="price_change")
    v["p1"] = _money(client, fy, ids, "purchase", "reg_sup", "20000.00",
                     day="2026-05-05", party_invoice_no="RS/1",
                     party_invoice_date="2026-05-04")
    v["dn1"] = _money(client, fy, ids, "debit_note", "reg_sup", "1000.00",
                      day="2026-05-12", against_voucher_id=v["p1"]["id"],
                      note_reason="price_change")
    v["p2"] = _money(client, fy, ids, "purchase", "steel", "700.00", rate="0",
                     day="2026-05-06")
    return client, fy, ids, v


def _get(client, path, **params):
    return client.get(f"/api/v1/gst/{path}", params=params)


def _ok(client, path, **params):
    r = _get(client, path, **params)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"
    return r.json()


# --- C-C2 periods -------------------------------------------------------------------
def test_periods_follow_the_company_setting(books):
    client, fy, _, _ = books
    body = _ok(client, "periods")
    assert body["frequency"] == "monthly"
    assert len(body["periods"]) == 12
    assert body["periods"][1] == {"key": "2026-05", "label": "May 2026",
                                  "from": "2026-05-01", "to": "2026-05-31"}
    assert _ok(client, "periods", fy_id=fy) == body
    assert client.patch("/api/v1/company", json={
        "gst_filing_frequency": "quarterly"}).status_code == 200
    q = _ok(client, "periods")
    assert q["frequency"] == "quarterly"
    assert [p["key"] for p in q["periods"]] == [
        "2026-27-Q1", "2026-27-Q2", "2026-27-Q3", "2026-27-Q4"]
    assert q["periods"][3] == {"key": "2026-27-Q4",
                               "label": "Q4 (Jan–Mar 2027)",
                               "from": "2027-01-01", "to": "2027-03-31"}
    # a month key still works for a quarterly company
    assert _ok(client, "gstr1", period=MAY)["period"] == MAY
    assert _get(client, "periods", fy_id="nope").status_code == 404


# --- C-C4 GSTR-1 ----------------------------------------------------------------------
def test_gstr1_sections(books):
    client, _, _, v = books
    g = _ok(client, "gstr1", period=MAY)
    assert set(g) == {"period", "company_gstin", "sections", "totals"}
    assert (g["period"], g["company_gstin"]) == (MAY, GSTIN_CO)
    s = g["sections"]
    assert set(s) == {"b2b", "b2cl", "b2cs", "cdnr", "cdnur", "exemp",
                      "hsn_b2b", "hsn_b2c", "docs"}
    b2b, = s["b2b"]
    assert {k: b2b[k] for k in ("gstin", "party_name", "invoice_no",
                                "invoice_date", "invoice_value",
                                "place_of_supply", "reverse_charge", "rate",
                                "taxable", "igst", "cgst", "sgst",
                                "cess")} == {
        "gstin": REG_INTRA, "party_name": "Reg Intra", "invoice_no": "S0001",
        "invoice_date": "2026-05-02", "invoice_value": "11800.00",
        "place_of_supply": "27", "reverse_charge": "N", "rate": "18",
        "taxable": "10000.00", "igst": "0.00", "cgst": "900.00",
        "sgst": "900.00", "cess": "0.00"}
    b2cl, = s["b2cl"]
    assert (b2cl["invoice_no"], b2cl["invoice_value"], b2cl["place_of_supply"],
            b2cl["taxable"], b2cl["igst"]) == (
        "S0002", "106200.00", "29", "90000.00", "16200.00")
    assert [(r["type"], r["place_of_supply"], r["rate"], r["taxable"],
             r["cgst"], r["sgst"]) for r in s["b2cs"]] == [
        ("OE", "27", "5", "5000.00", "125.00", "125.00"),
        ("OE", "27", "18", "1000.00", "90.00", "90.00")]
    cdnr, = s["cdnr"]
    assert (cdnr["gstin"], cdnr["note_no"], cdnr["note_type"],
            cdnr["original_invoice_no"], cdnr["original_invoice_date"],
            cdnr["taxable"], cdnr["cgst"]) == (
        REG_INTRA, "CN0001", "C", "S0001", "2026-05-02", "1000.00", "90.00")
    cdnur, = s["cdnur"]
    assert (cdnur["ur_type"], cdnur["note_no"], cdnur["original_invoice_no"],
            cdnur["taxable"], cdnur["igst"]) == (
        "B2CL", "CN0002", "S0002", "2000.00", "360.00")
    assert all(r["nil_rated"] == "0.00" for r in s["exemp"])
    # money-only entries carry no HSN: all of it under a blank HSN
    assert [(r["hsn"], r["rate"], r["taxable"]) for r in s["hsn_b2b"]] == [
        (None, "18", "9000.00")]                      # 10,000 − 1,000
    assert [(r["hsn"], r["rate"], r["taxable"]) for r in s["hsn_b2c"]] == [
        (None, "5", "5000.00"), (None, "18", "89000.00")]  # 90k + 1k − 2k
    assert s["docs"] == [
        {"nature": "Invoices for outward supply", "from": "S0001",
         "to": "S0008", "total": 8, "cancelled": 4},
        {"nature": "Credit note", "from": "CN0001", "to": "CN0002",
         "total": 2, "cancelled": 0}]
    t = g["totals"]
    assert t["overall"] == {"taxable": "103000.00", "igst": "15840.00",
                            "cgst": "1025.00", "sgst": "1025.00",
                            "cess": "0.00"}
    assert t["b2cs"]["taxable"] == "6000.00"


# --- C-C5 GSTR-3B --------------------------------------------------------------------
def test_gstr3b(books):
    client, _, _, _ = books
    b = _ok(client, "gstr3b", period=MAY)
    assert set(b) == {"period", "3_1", "4", "5", "6_1", "itc_basis"}
    assert b["3_1"]["a"] == {"taxable": "103000.00", "igst": "15840.00",
                             "cgst": "1025.00", "sgst": "1025.00",
                             "cess": "0.00"}
    assert b["4"]["a5"] == {"igst": "3420.00", "cgst": "0.00", "sgst": "0.00",
                            "cess": "0.00"}
    assert b["4"]["net"] == b["4"]["a5"]
    assert b["5"] == {"inter": "0.00", "intra": "700.00"}
    heads = {h["head"]: h for h in b["6_1"]["heads"]}
    assert heads["IGST"]["paid_by"]["igst"] == "3420.00"
    assert (heads["IGST"]["cash"], heads["CGST"]["cash"],
            heads["SGST"]["cash"]) == ("12420.00", "1025.00", "1025.00")
    assert b["itc_basis"] == "books"


def test_quarter_view(books):
    """In Q1 the 5 June reversal of S0008 falls inside the period, so S0008
    drops out (−1,000 / 90 / 90) and its exception goes away."""
    client, _, _, v = books
    b = _ok(client, "gstr3b", period="2026-27-Q1")
    assert b["period"] == "2026-27-Q1"
    assert b["3_1"]["a"] == {"taxable": "102000.00", "igst": "15840.00",
                             "cgst": "935.00", "sgst": "935.00",
                             "cess": "0.00"}
    kinds = {(e["number"], e["kind"]) for e in
             _ok(client, "exceptions", period="2026-27-Q1")}
    assert ("S0008", "reversed_later") not in kinds
    # April + May + June add up to the quarter except for S0008
    months = [_ok(client, "gstr3b", period=f"2026-0{m}")["3_1"]["a"]
              for m in (4, 5, 6)]
    assert sum(float(m["taxable"]) for m in months) - 1000 == 102000.0


# --- C-C6 registers -------------------------------------------------------------------
def test_registers_and_filters(books):
    client, _, ids, v = books
    out = _ok(client, "registers/output", period=MAY)
    assert set(out) == {"period", "kind", "rows", "totals"}
    assert [(r["number"], r["type"], r["rate"], r["taxable"], r["total"])
            for r in out["rows"]] == [
        ("S0001", "sales", "18", "10000.00", "11800.00"),
        ("S0002", "sales", "18", "90000.00", "106200.00"),
        ("S0003", "sales", "5", "5000.00", "5250.00"),
        ("CN0001", "credit_note", "18", "-1000.00", "-1180.00"),
        ("CN0002", "credit_note", "18", "-2000.00", "-2360.00"),
        ("S0008", "sales", "18", "1000.00", "1180.00")]
    assert out["rows"][0]["voucher_id"] == v["s1"]["id"]
    assert out["totals"] == {"taxable": "103000.00", "igst": "15840.00",
                             "cgst": "1025.00", "sgst": "1025.00",
                             "cess": "0.00", "total": "120890.00"}
    one = _ok(client, "registers/output", period=MAY,
              party_ledger_id=ids["reg_intra"])
    assert [r["number"] for r in one["rows"]] == ["S0001", "CN0001"]
    assert one["totals"]["taxable"] == "9000.00"
    five = _ok(client, "registers/output", period=MAY, gst_rate="5")
    assert [r["number"] for r in five["rows"]] == ["S0003"]
    inp = _ok(client, "registers/input", period=MAY)
    assert [(r["number"], r["invoice_no"], r["gstin"], r["igst"])
            for r in inp["rows"]] == [
        ("P0001", "RS/1", REG_SUPPLIER, "3600.00"),
        ("P0002", None, None, "0.00"),
        ("DN0001", "DN0001", REG_SUPPLIER, "-180.00")]
    assert inp["totals"]["igst"] == "3420.00"


# --- C-C7 exceptions ------------------------------------------------------------------
def test_exceptions(books):
    client, _, _, v = books
    rows = _ok(client, "exceptions", period=MAY)
    assert isinstance(rows, list)
    assert set(rows[0]) == {"voucher_id", "number", "type", "date", "kind",
                            "message", "treatment"}
    kinds = {(e["number"], e["kind"], e["treatment"]) for e in rows}
    assert ("S0008", "reversed_later", "included") in kinds
    assert ("P0002", "purchase_without_invoice_no", "included") in kinds
    assert ("S0001", "missing_hsn", "included") in kinds
    # cancelled / same-period reversed / contras never appear
    assert not {n for n, _, _ in kinds} & {"S0004", "S0005", "S0006", "S0007"}
    # purchases never get missing_hsn (the HSN summary is outward only)
    assert ("P0001", "missing_hsn", "included") not in kinds


# --- errors -------------------------------------------------------------------------------
def test_bad_period_is_422(client):
    _org_company(client, gstin=GSTIN_CO)
    for path in ROUTES + ("gstr1.xlsx", "gstr3b.xlsx",
                          "registers/output.xlsx"):
        for period in (None, "2026-13", "May", "2026-28-Q1"):
            r = _get(client, path,
                     **({} if period is None else {"period": period}))
            assert r.status_code == 422, (path, period, r.text)
            assert r.json()["detail"] == (
                "period must be a month like 2026-05 or a quarter like "
                "2026-27-Q1" if period != "2026-28-Q1" else
                "period '2026-28-Q1' is not a valid quarter key")


def test_bad_register_filters(books):
    client = books[0]
    for params, msg in (({"party_ledger_id": "x"},
                         "party_ledger_id must be a ledger id"),
                        ({"gst_rate": "abc"}, "gst_rate must be a number like 18"),
                        ({"gst_rate": "-1"},
                         "gst_rate must be a number from 0 to 100")):
        r = _get(client, "registers/input", period=MAY, **params)
        assert (r.status_code, r.json()["detail"]) == (422, msg)
    assert _get(client, "registers/both", period=MAY).status_code == 404
    assert _get(client, "registers/both.xlsx", period=MAY).status_code == 404


def test_signed_out_is_401(books):
    other = _new_client(books[0])
    assert _get(other, "gstr1", period=MAY).status_code == 401


# --- C-C8 Excel ---------------------------------------------------------------------------
def _xlsx(client, path, filename, **params):
    r = _get(client, path, **params)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert r.headers["content-disposition"] == (
        f'attachment; filename="{filename}"')
    return load_workbook(io.BytesIO(r.content))


def test_excel_downloads_open_with_the_expected_sheets(books):
    client = books[0]
    wb = _xlsx(client, "gstr1.xlsx", f"GSTR1_{GSTIN_CO}_{MAY}.xlsx",
               period=MAY)
    assert wb.sheetnames == ["b2b", "b2cl", "b2cs", "cdnr", "cdnur", "exemp",
                             "hsn(b2b)", "hsn(b2c)", "docs"]
    b2b = [list(r) for r in wb["b2b"].iter_rows(values_only=True)]
    assert b2b[0][:4] == ["GSTIN/UIN of Recipient", "Receiver Name",
                          "Invoice Number", "Invoice date"]
    assert b2b[1][0] == REG_INTRA and b2b[1][2] == "S0001"
    assert b2b[1][5] == "27-Maharashtra"
    assert float(b2b[1][11]) == 10000.0                 # Taxable Value
    docs = list(wb["docs"].iter_rows(values_only=True))
    assert docs[1] == ("Invoices for outward supply", "S0001", "S0008", 8, 4)

    wb = _xlsx(client, "gstr3b.xlsx", f"GSTR3B_{GSTIN_CO}_{MAY}.xlsx",
               period=MAY)
    assert wb.sheetnames == ["GSTR-3B"]
    cells = [c for r in wb["GSTR-3B"].iter_rows(values_only=True) for c in r]
    assert "6.1 Payment of tax" in cells and "IGST" in cells

    wb = _xlsx(client, "registers/output.xlsx",
               f"GST_Output_Register_{GSTIN_CO}_{MAY}.xlsx", period=MAY,
               gst_rate="18")
    assert wb.sheetnames == ["Output Register"]
    rows = list(wb["Output Register"].iter_rows(values_only=True))
    assert rows[0][:3] == ("Date", "Voucher No.", "Type")
    assert [r[1] for r in rows[1:-1]] == ["S0001", "S0002", "CN0001",
                                         "CN0002", "S0008"]
    assert rows[-1][0] == "Total"
    wb = _xlsx(client, "registers/input.xlsx",
               f"GST_Input_Register_{GSTIN_CO}_{MAY}.xlsx", period=MAY)
    assert wb.sheetnames == ["Input Register"]


# --- RLS -------------------------------------------------------------------------------------
def test_another_company_sees_nothing(books):
    client, _, _, _ = books
    org = client.get("/api/v1/company").json()["company"]["org_id"]
    r = client.post(f"/api/v1/orgs/{org}/companies",
                    json={"name": "Co B", "gstin": "29AAAAA0000A1Z9"})
    assert r.status_code == 201, r.text        # active company is now B
    g = _ok(client, "gstr1", period=MAY)
    assert all(rows == [] for name, rows in g["sections"].items()
               if name != "exemp")
    assert g["totals"]["overall"]["taxable"] == "0.00"
    b = _ok(client, "gstr3b", period=MAY)
    assert b["3_1"]["a"]["taxable"] == "0.00" and b["4"]["a5"]["igst"] == "0.00"
    for kind in ("output", "input"):
        assert _ok(client, f"registers/{kind}", period=MAY)["rows"] == []
    assert _ok(client, "exceptions", period=MAY) == []
