"""Plan 0018 D4 — the reconciliation API over real posted vouchers (contract
D-C6, D-C7) and GSTR-3B with ``itc_basis=reconciliation``.

Company in Odisha (21). Purchases (money-only entries, posted) against the
sample GSTR-2A download (May 2026):

  P Kediya (21)  "93"          7,499.95 @18 CGST/SGST 675.00 → matched (exact;
                                portal 674.99, within ₹1)
  P Mamta (22)   "MISALES124" 44,491.53 @18 IGST 8,008.48   → matched
                                (normalised "MI-SALES/124"; portal 8,008.47)
  P Acme (27)    "AT/001"     10,027.78 @18 IGST 1,805.00   → amount mismatch
                                (portal 10,000 / 1,800: ₹5 off)
  —              "AT/002"     portal only, no rate printed  → missing in books,
                                rate_derived
  P Vindhya (21) "VC-7" 14 May 20,000 inter IGST 3,600      → suggested
                                (portal "VC/2026/07" 12 May, IGST 3,600)
  P Acme         "AT/099" 20 May 3,000 IGST 540             → missing in portal
  P Acme         "AT/050" 15 Apr 2,000 IGST 360             → missing in portal
                                (previous month, not matched before)
"""
from __future__ import annotations

import io
from decimal import Decimal as D
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from test_accounting_api import (_create_fy, _new_client,  # noqa: F401
                                 _org_company, _signin)
from test_credit_notes_api import _create, _entry, _post
from test_entries_api import _ledger

GSTIN_CO = "21AAAHN9743B1ZL"
KEDIYA = "21DIBPK1471D1ZX"
MAMTA = "22DFPPG1071A1Z2"
ACME = "27AAKCS1234M1Z3"
VINDHYA = "21AAEFV5183H1Z7"
MAY = "2026-05"
ROOT = "/api/v1/gst/recon/runs"
SAMPLE = (Path(__file__).resolve().parents[2] / "assets" / "gstr2a"
          / "GSTR-2A-sample.xlsx")
HEADER = ["GSTIN of supplier", "Trade/Legal name", "Invoice number",
          "Invoice Date", "Invoice Value(₹)", "Place of supply",
          "Reverse charge", "Rate(%)", "Taxable Value", "Integrated Tax paid",
          "Central Tax paid", "State/UT Tax paid", "Cess"]
Z = "0.00"


def _xlsx_bytes(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "B2B"
    ws.append(HEADER)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _buy(client, fy, ids, party, no, taxable, day, **kw):
    return _post(client, _create(client, _entry(
        fy, ids, "purchase", party, taxable_value=taxable, gst_rate="18",
        date=day, party_invoice_no=no, party_invoice_date=day, **kw))["id"])


@pytest.fixture()
def books(client):
    org_id, company_id = _org_company(client, gstin=GSTIN_CO)
    fy = _create_fy(client)
    ids = {name: _ledger(client, {"kind": "supplier", "name": name,
                                  "gstin": gstin})
           for name, gstin in (("Kediya", KEDIYA), ("Mamta", MAMTA),
                               ("Acme", ACME), ("Vindhya", VINDHYA))}
    v = {"kediya": _buy(client, fy, ids, "Kediya", "93", "7499.95",
                        "2026-05-08"),
         "mamta": _buy(client, fy, ids, "Mamta", "MISALES124", "44491.53",
                       "2026-05-28"),
         "at001": _buy(client, fy, ids, "Acme", "AT/001", "10027.78",
                       "2026-05-05"),
         "vc7": _buy(client, fy, ids, "Vindhya", "VC-7", "20000.00",
                     "2026-05-14", place_of_supply="inter"),
         "at099": _buy(client, fy, ids, "Acme", "AT/099", "3000.00",
                       "2026-05-20"),
         "at050": _buy(client, fy, ids, "Acme", "AT/050", "2000.00",
                       "2026-04-15")}
    return client, fy, ids, v, (org_id, company_id)


def _upload(client, data=None, expect=201, name="GSTR-2A.xlsx", **form):
    form = {"period": MAY, "source_kind": "gstr2a", **form}
    r = client.post(ROOT, data=form, files={"file": (
        name, SAMPLE.read_bytes() if data is None else data,
        "application/octet-stream")})
    assert r.status_code == expect, r.text
    return r.json()["run"] if expect == 201 else r.json()["detail"]


def _detail(client, run_id, expect=200, **params):
    r = client.get(f"{ROOT}/{run_id}", params=params)
    assert r.status_code == expect, r.text
    if expect == 200:
        assert r.headers["cache-control"] == "private, no-store"
    return r.json()


def _act(client, run_id, result_id, expect=201, **body):
    r = client.post(f"{ROOT}/{run_id}/results/{result_id}/actions", json=body)
    assert r.status_code == expect, r.text
    return r.json() if expect == 201 else r.json()["detail"]


def _by_doc(detail):
    out = {}
    for it in detail["results"]["items"]:
        key = (it["portal"]["doc_no"] if it["portal"]
               else it["book"]["invoice_no"])
        out[key] = it
    return out


# --- POST /runs ----------------------------------------------------------------------
def test_create_run_matches_the_sample_against_the_books(books):
    client, _, _, v, _ = books
    run = _upload(client)
    assert run["period"] == MAY and run["source_kind"] == "gstr2a"
    assert run["status"] == "ready" and run["file_name"] == "GSTR-2A.xlsx"
    assert run["period_from"] == "2026-05-01" and run["period_to"] == \
        "2026-05-31"
    assert run["config"] == {"tolerance": "1.00", "date_window_days": 7}
    assert len(run["file_sha256"]) == 64 and run["created_by_name"]
    assert run["counts"] == {"matched": 2, "amount_mismatch": 1,
                             "missing_in_portal": 2, "missing_in_books": 1,
                             "suggested": 1, "unreadable": 0, "total": 7}

    d = _detail(client, run["id"])
    assert d["run"]["id"] == run["id"] and d["results"]["total"] == 7
    rows = _by_doc(d)
    k = rows["93"]
    assert (k["outcome"], k["match_kind"], k["state"]) == (
        "matched", "exact", "open")
    assert k["book"]["voucher_id"] == v["kediya"]["id"]
    assert k["book"]["number"] == v["kediya"]["number"]
    assert k["book"]["party_name"] == "Kediya" and k["book"]["gstin"] == KEDIYA
    assert k["diffs"] == {"taxable": Z, "igst": Z, "cgst": "0.01",
                          "sgst": "0.01", "cess": Z}
    assert k["portal"]["lines"] == [{"rate": "18", "taxable": "7499.95",
                                     "igst": Z, "cgst": "674.99",
                                     "sgst": "674.99", "cess": Z}]
    assert (rows["MI-SALES/124"]["outcome"],
            rows["MI-SALES/124"]["match_kind"]) == ("matched", "normalised")
    a1 = rows["AT/001"]
    assert a1["outcome"] == "amount_mismatch"
    assert a1["diffs"]["igst"] == "5.00" and a1["diffs"]["taxable"] == "27.78"
    a2 = rows["AT/002"]
    assert (a2["outcome"], a2["book"], a2["diffs"], a2["flags"]) == (
        "missing_in_books", None, None, ["rate_derived"])
    vc = rows["VC/2026/07"]
    assert (vc["outcome"], vc["match_kind"]) == ("suggested", "suggested")
    assert vc["book"]["invoice_no"] == "VC-7"
    assert rows["AT/099"]["outcome"] == "missing_in_portal"
    assert rows["AT/099"]["portal"] is None
    assert rows["AT/050"]["outcome"] == "missing_in_portal"
    # portal documents first (file order), then book-only vouchers
    assert [it["portal"]["row_no"] for it in d["results"]["items"][:5]] == [
        1, 2, 3, 4, 5]

    assert d["summary"] == {
        "itc_books": {"igst": "14313.48", "cgst": "675.00", "sgst": "675.00",
                      "cess": Z},
        "itc_portal": {"igst": "14308.47", "cgst": "674.99",
                       "sgst": "674.99", "cess": Z},
        "eligible": {"igst": "8008.47", "cgst": "674.99", "sgst": "674.99",
                     "cess": Z},
        "at_risk": {"igst": "4500.00", "cgst": Z, "sgst": Z, "cess": Z},
        "mismatch": {"igst": "5.00", "cgst": Z, "sgst": Z, "cess": Z},
        "not_in_books": {"igst": "4500.00", "cgst": Z, "sgst": Z, "cess": Z}}



def test_create_run_is_audited_and_stores_the_file(books, engine):
    from sqlalchemy import text
    client, _, _, _, (org_id, company_id) = books
    run = _upload(client)
    with engine.connect() as c:
        c.execute(text("SELECT set_config('app.current_org_id', :o, false), "
                       "set_config('app.current_company_id', :c, false)"),
                  {"o": org_id, "c": company_id})
        audit = c.execute(text(
            "SELECT action, entity_type FROM audit_logs WHERE entity_id = "
            ":r"), {"r": run["id"]}).all()
        ref = c.execute(text("SELECT file_ref FROM gst_recon_runs WHERE id = "
                             ":r"), {"r": run["id"]}).scalar()
        rows = c.execute(text("SELECT count(*) FROM gst_recon_portal_rows "
                              "WHERE run_id = :r"), {"r": run["id"]}).scalar()
    assert audit == [("gst_recon.create", "gst_recon_run")]
    assert ref.endswith(f"{run['id']}.xlsx") and f"company/{company_id}/" in ref
    assert rows == 5


@pytest.mark.parametrize("form,data,status,text", [
    ({"source_kind": "gstr2b"}, None, 422, "GSTR-2B"),
    ({"source_kind": "other"}, None, 422, "source_kind"),
    ({"period": "2026-13"}, None, 422, "period"),
    ({"period": ""}, None, 422, "period"),
    ({"tolerance": "101"}, None, 422, "tolerance"),
    ({"date_window_days": "40"}, None, 422, "date_window_days"),
    ({}, "header-only", 422, "could not be read"),
    ({}, b"%PDF-1.4 not a workbook", 415, "accepted type"),
])
def test_bad_requests_save_nothing(books, form, data, status, text):
    client = books[0]
    if data == "header-only":
        data = _xlsx_bytes([["Total", None, None, None, None, None, None,
                             None, 0]])
    detail = _upload(client, data=data, expect=status, **form)
    assert text in detail
    r = client.get(ROOT)
    assert r.status_code == 200 and r.json() == []


def test_options_are_stored_and_change_the_matching(books):
    client = books[0]
    run = _upload(client, tolerance="30", date_window_days="0")
    assert run["config"] == {"tolerance": "30.00", "date_window_days": 0}
    # ₹27.78 taxable / ₹5 IGST now within tolerance; VC no longer suggested
    # (2 days apart > 0)
    c = run["counts"]
    assert (c["matched"], c["amount_mismatch"], c["suggested"]) == (3, 0, 0)


# --- GET /runs ------------------------------------------------------------------------
def test_list_newest_first_and_rerun_creates_a_new_run(books):
    client = books[0]
    first = _upload(client)
    second = _upload(client, name="again.xlsx")
    assert first["id"] != second["id"]
    runs = client.get(ROOT, params={"period": MAY}).json()
    assert [r["id"] for r in runs] == [second["id"], first["id"]]
    assert set(runs[0]) >= {"id", "period", "source_kind", "file_name",
                            "created_at", "created_by_name", "counts"}
    assert client.get(ROOT, params={"period": "2026-06"}).json() == []
    assert len(client.get(ROOT).json()) == 2
    assert client.get(ROOT, params={"period": "bad"}).status_code == 422
    # the first run is unchanged and still viewable
    assert _detail(client, first["id"])["run"]["counts"] == first["counts"]


# --- GET /runs/{id} -------------------------------------------------------------------
def test_detail_filters_search_and_paging(books):
    client = books[0]
    run = _upload(client)
    rid = run["id"]
    d = _detail(client, rid, outcome="missing_in_portal")
    assert d["results"]["total"] == 2
    assert {it["book"]["invoice_no"] for it in d["results"]["items"]} == {
        "AT/099", "AT/050"}
    d = _detail(client, rid, flag="rate_derived")
    assert [it["portal"]["doc_no"] for it in d["results"]["items"]] == [
        "AT/002"]
    assert _detail(client, rid, q="mamta")["results"]["total"] == 1
    assert _detail(client, rid, q="vc2026")["results"]["total"] == 1
    assert _detail(client, rid, q=ACME)["results"]["total"] == 4
    p = _detail(client, rid, page="2", page_size="3")
    assert p["results"]["total"] == 7 and len(p["results"]["items"]) == 3
    assert [it["portal"]["row_no"] for it in p["results"]["items"][:2]] == [
        4, 5]
    assert p["results"]["items"][2]["portal"] is None
    for bad in ({"outcome": "nope"}, {"flag": "nope"}, {"page": "0"},
                {"page_size": "500"}):
        assert client.get(f"{ROOT}/{rid}", params=bad).status_code == 422
    assert client.get(f"{ROOT}/not-a-uuid").status_code == 404
    assert client.get(
        f"{ROOT}/00000000-0000-0000-0000-000000000000").status_code == 404


# --- actions ------------------------------------------------------------------------------
def test_action_rules(books):
    client, _, _, v, _ = books
    run = _upload(client)
    rid = run["id"]
    rows = _by_doc(_detail(client, rid))
    matched, mism = rows["93"]["id"], rows["AT/001"]["id"]
    sugg, only_p = rows["VC/2026/07"]["id"], rows["AT/002"]["id"]
    only_b = rows["AT/099"]["id"]

    # wrong action for the outcome → 409
    assert "suggested" in _act(client, rid, matched, 409, action="accept")
    _act(client, rid, mism, 409, action="reject")
    _act(client, rid, matched, 409, action="resolve", note="ok")
    _act(client, rid, sugg, 409, action="link", voucher_id=v["at099"]["id"])
    _act(client, rid, only_b, 409, action="link", voucher_id=v["at099"]["id"])
    # bad input → 422
    _act(client, rid, mism, 422, action="resolve")
    _act(client, rid, mism, 422, action="resolve", note="   ")
    _act(client, rid, mism, 422, action="explode", note="x")
    _act(client, rid, only_p, 422, action="link")
    _act(client, rid, only_p, 422, action="link", voucher_id="nope")
    _act(client, rid, only_p, 404, action="link",
         voucher_id="00000000-0000-0000-0000-000000000000")
    _act(client, rid, "00000000-0000-0000-0000-000000000000", 404,
         action="ignore", note="x")

    out = _act(client, rid, sugg, action="accept")
    assert out["action"]["action"] == "accept"
    assert out["result"]["state"] == "accept"
    assert out["summary"]["eligible"]["igst"] == "11608.47"   # + 3,600
    assert out["summary"]["at_risk"]["igst"] == "900.00"
    out = _act(client, rid, mism, action="resolve", note="supplier to amend")
    assert (out["result"]["state"], out["result"]["state_note"]) == (
        "resolve", "supplier to amend")
    _act(client, rid, only_b, action="ignore", note="checked")
    # a later action replaces the state
    out = _act(client, rid, sugg, action="reject")
    assert out["result"]["state"] == "reject"
    assert out["summary"]["eligible"]["igst"] == "8008.47"


def test_link_rules(books):
    client, _, _, v, _ = books
    run = _upload(client)
    rid = run["id"]
    rows = _by_doc(_detail(client, rid))
    only_p = rows["AT/002"]["id"]
    # other supplier's voucher, an already matched voucher → 409
    assert "GSTIN" in _act(client, rid, only_p, 409, action="link",
                           voucher_id=v["kediya"]["id"])
    assert "already matched" in _act(client, rid, only_p, 409, action="link",
                                      voucher_id=v["at001"]["id"])
    # the suggested voucher is taken until the suggestion is rejected
    vc_doc = rows["VC/2026/07"]["id"]
    _act(client, rid, vc_doc, action="reject")
    out = _act(client, rid, only_p, action="link", voucher_id=v["at099"]["id"])
    assert out["result"]["state"] == "link"
    assert out["result"]["linked_book"]["voucher_id"] == v["at099"]["id"]
    s = out["summary"]
    assert s["eligible"]["igst"] == "8548.47"               # + min(900, 540)
    assert s["not_in_books"]["igst"] == "3600.00"           # VC rejected
    assert s["at_risk"]["igst"] == "3960.00"                # 360 + 3,600
    after = _by_doc(_detail(client, rid))
    assert after["AT/099"]["state"] == "link"               # paired by the link
    # a later action replaces the link; linking again is allowed
    _act(client, rid, only_p, action="ignore", note="undo the link")
    out = _act(client, rid, only_p, action="link", voucher_id=v["at099"]["id"])
    assert out["result"]["state"] == "link"


def test_actions_need_vouchers_write_and_reads_need_reports_read(books):
    client, _, _, _, (org_id, company_id) = books
    run = _upload(client)
    rid = run["id"]
    item = _detail(client, rid)["results"]["items"][0]
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "aud@x.com",
                      "grants": [{"company_id": company_id,
                                  "role": "auditor"}]})
    auditor = _new_client(client)
    _signin(auditor, "auditor", "aud@x.com")
    assert auditor.get(f"{ROOT}/{rid}").status_code == 200
    assert auditor.get(ROOT).status_code == 200
    assert auditor.post(f"{ROOT}/{rid}/results/{item['id']}/actions",
                        json={"action": "ignore", "note": "x"}
                        ).status_code == 403
    r = auditor.post(ROOT, data={"period": MAY}, files={"file": (
        "x.xlsx", SAMPLE.read_bytes(), "application/octet-stream")})
    assert r.status_code == 403
    assert _new_client(client).get(ROOT).status_code == 401


# --- export ------------------------------------------------------------------------------
def test_xlsx_export_one_sheet_per_outcome(books):
    client = books[0]
    run = _upload(client)
    r = client.get(f"{ROOT}/{run['id']}.xlsx")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert r.headers["content-disposition"] == (
        f'attachment; filename="GST_Recon_{MAY}_{run["id"][:8]}.xlsx"')
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Matched", "Amount mismatch", "Not in portal",
                             "Not in books", "Suggested"]
    assert [wb[s].max_row - 1 for s in wb.sheetnames] == [2, 1, 2, 1, 1]
    head = [c.value for c in wb["Amount mismatch"][1]]
    row = [c.value for c in wb["Amount mismatch"][2]]
    assert row[head.index("Portal doc no.")] == "AT/001"
    assert row[head.index("Diff IGST")] == 5
    assert client.get(f"{ROOT}/00000000-0000-0000-0000-000000000000.xlsx"
                      ).status_code == 404


# --- books scope: previous months -----------------------------------------------------
def test_earlier_month_matched_in_its_own_run_drops_out(books):
    client = books[0]
    april = _upload(client, period="2026-04", data=_xlsx_bytes([
        [ACME, "Acme", "AT/050", "15-04-2026", 2360, "21-Odisha", "N", 18,
         2000, 360, 0, 0, 0]]))
    assert april["counts"]["matched"] == 1
    may = _upload(client)
    assert may["counts"]["missing_in_portal"] == 1
    rows = _by_doc(_detail(client, may["id"]))
    assert "AT/050" not in rows and "AT/099" in rows
    # re-running April still sees its own voucher (same period not excluded)
    again = _upload(client, period="2026-04", data=_xlsx_bytes([
        [ACME, "Acme", "AT/050", "15-04-2026", 2360, "21-Odisha", "N", 18,
         2000, 360, 0, 0, 0]]))
    assert again["counts"]["matched"] == 1


# --- GSTR-3B itc_basis (D-C7) -----------------------------------------------------------
def test_gstr3b_itc_basis_reconciliation(books):
    client = books[0]
    r = client.get("/api/v1/gst/gstr3b",
                   params={"period": MAY, "itc_basis": "reconciliation"})
    assert r.status_code == 409
    assert r.json()["detail"] == "No reconciliation run for this period"
    assert client.get("/api/v1/gst/gstr3b", params={
        "period": MAY, "itc_basis": "both"}).status_code == 422
    books_3b = client.get("/api/v1/gst/gstr3b", params={"period": MAY}).json()
    assert books_3b["itc_basis"] == "books" and "itc_run_id" not in books_3b

    _upload(client)
    latest = _upload(client, name="latest.xlsx")
    rid = latest["id"]
    sugg = next(it for it in _detail(client, rid, outcome="suggested")[
        "results"]["items"])
    _act(client, rid, sugg["id"], action="accept")
    rec = client.get("/api/v1/gst/gstr3b", params={
        "period": MAY, "itc_basis": "reconciliation"}).json()
    assert rec["itc_basis"] == "reconciliation" and rec["itc_run_id"] == rid
    assert rec["4"]["a5"] == {"igst": "11608.47", "cgst": "674.99",
                              "sgst": "674.99", "cess": Z}
    assert rec["4"]["net"] == rec["4"]["a5"]
    # books figure unchanged (May books only: 1,805 + 8,008.48 + 3,600 + 540)
    again = client.get("/api/v1/gst/gstr3b", params={"period": MAY}).json()
    assert again == books_3b
    assert D(again["4"]["a5"]["igst"]) == D("13953.48")
    x = client.get("/api/v1/gst/gstr3b.xlsx", params={
        "period": MAY, "itc_basis": "reconciliation"})
    assert x.status_code == 200


# --- RLS --------------------------------------------------------------------------------------
def test_another_company_sees_no_runs(books):
    client, _, _, v, _ = books
    run = _upload(client)
    item = _detail(client, run["id"])["results"]["items"][0]
    org = client.get("/api/v1/company").json()["company"]["org_id"]
    r = client.post(f"/api/v1/orgs/{org}/companies",
                    json={"name": "Co B", "gstin": "29AAAAA0000A1ZY"})
    assert r.status_code == 201, r.text        # active company is now B
    assert client.get(ROOT).json() == []
    assert client.get(f"{ROOT}/{run['id']}").status_code == 404
    assert client.get(f"{ROOT}/{run['id']}.xlsx").status_code == 404
    _act(client, run["id"], item["id"], 404, action="ignore", note="x")
    assert client.get("/api/v1/gst/gstr3b", params={
        "period": MAY, "itc_basis": "reconciliation"}).status_code == 409
