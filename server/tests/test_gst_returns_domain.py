"""Plan 0018 C2 — pure GST returns domain (contract C-C2…C-C7).

Every expected figure is computed by hand in the comments. Company state 21
(Odisha). ``D`` builds a Decimal; ``v`` builds a GstVoucher.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain import gst_returns as gr
from app.domain.gst_returns import Line, Original

D = Decimal
ST = "21"
MAY = gr.parse_period("2026-05")
REG_OD = "21AAAAA1111A1Z1"       # registered customer, Odisha
REG_MH = "27BBBBB2222B1Z2"       # registered customer, Maharashtra
SALES_T, CN_T = uuid.uuid4(), uuid.uuid4()


def v(nature="sales", number="S0001", day=date(2026, 5, 10), *, lines=(),
      status="posted", **kw) -> gr.GstVoucher:
    kw.setdefault("voucher_type_id",
                  {"sales": SALES_T, "credit_note": CN_T}.get(nature))
    return gr.GstVoucher(id=kw.pop("id", uuid.uuid4()), nature=nature,
                         number=number, date=day, status=status,
                         lines=tuple(lines), **kw)


def L(rate, taxable, igst="0", cgst="0", sgst="0", **kw) -> Line:
    return Line(gst_rate=D(rate), taxable=D(taxable), igst=D(igst),
                cgst=D(cgst), sgst=D(sgst), **kw)


def money_of(row, *keys):
    return tuple(row[k] for k in keys)


# --- periods (C-C2) -----------------------------------------------------------
def test_parse_month_and_quarter_keys():
    p = gr.parse_period("2026-05")
    assert (p.key, p.label, p.start, p.end) == (
        "2026-05", "May 2026", date(2026, 5, 1), date(2026, 5, 31))
    assert gr.parse_period("2027-02").end == date(2027, 2, 28)
    q1 = gr.parse_period("2026-27-Q1")
    assert (q1.start, q1.end, q1.label) == (
        date(2026, 4, 1), date(2026, 6, 30), "Q1 (Apr–Jun 2026)")
    q3 = gr.parse_period("2026-27-Q3")
    assert (q3.start, q3.end) == (date(2026, 10, 1), date(2026, 12, 31))
    q4 = gr.parse_period("2026-27-Q4")
    assert (q4.start, q4.end, q4.label) == (
        date(2027, 1, 1), date(2027, 3, 31), "Q4 (Jan–Mar 2027)")


@pytest.mark.parametrize("bad", ["", None, "2026-13", "2026-00", "2026-5",
                                 "2026-28-Q1", "2026-27-Q5", "2026-Q1",
                                 "May 2026", "2026-05-01"])
def test_bad_period_keys(bad):
    with pytest.raises(gr.PeriodError):
        gr.parse_period(bad)


def test_periods_for_fy_monthly_and_quarterly():
    kw = dict(start=date(2026, 4, 1), end=date(2027, 3, 31), label="FY 2026-27")
    months = gr.periods_for_fy(frequency="monthly", **kw)
    assert [p.key for p in months][:2] == ["2026-04", "2026-05"]
    assert len(months) == 12 and months[-1].key == "2027-03"
    qs = gr.periods_for_fy(frequency="quarterly", **kw)
    assert [p.key for p in qs] == ["2026-27-Q1", "2026-27-Q2", "2026-27-Q3",
                                   "2026-27-Q4"]
    assert [(p.start, p.end) for p in qs] == [
        (date(2026, 4, 1), date(2026, 6, 30)),
        (date(2026, 7, 1), date(2026, 9, 30)),
        (date(2026, 10, 1), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 3, 31))]
    # each quarter is exactly its three months
    for i, q in enumerate(qs):
        three = months[3 * i:3 * i + 3]
        assert (three[0].start, three[-1].end) == (q.start, q.end)


# --- selection (C-C3) ---------------------------------------------------------------
def test_selection_rules():
    ok = v(number="S0001", lines=[L(18, 100, cgst=9, sgst=9)])
    cancelled = v(number="S0002", status="cancelled",
                  lines=[L(18, 100, cgst=9, sgst=9)])
    contra = v(number="S0003", is_correction=True,
               lines=[L(18, 100, cgst=9, sgst=9)])
    rev_same = v(number="S0004", reversal_date=date(2026, 5, 20),
                 lines=[L(18, 100, cgst=9, sgst=9)])
    rev_later = v(number="S0005", reversal_date=date(2026, 6, 2),
                  lines=[L(18, 100, cgst=9, sgst=9)])
    no_lines = v(number="S0006", gst_detail_status="incomplete")
    incomplete = v(number="S0007", gst_detail_status="incomplete",
                   lines=[L(18, 100, cgst=9, sgst=9)])
    draft = v(number=None, status="draft", lines=[L(18, 100, cgst=9, sgst=9)])
    april = v(number="S0000", day=date(2026, 4, 30),
              lines=[L(18, 100, cgst=9, sgst=9)])
    journal = v(nature="journal", number="J0001")
    sel = gr.select([ok, cancelled, contra, rev_same, rev_later, no_lines,
                     incomplete, draft, april, journal], MAY)
    assert [x.number for x in sel.included] == ["S0001", "S0005", "S0007"]
    kinds = {(gr.exceptions_list(sel)[i]["number"], e["kind"], e["treatment"])
             for i, e in enumerate(gr.exceptions_list(sel))}
    assert kinds == {("S0005", "reversed_later", "included"),
                     ("S0006", "no_gst_lines", "excluded"),
                     ("S0007", "incomplete_gst_detail", "included"),
                     # money-only lines carry no HSN
                     ("S0001", "missing_hsn", "included"),
                     ("S0005", "missing_hsn", "included"),
                     ("S0007", "missing_hsn", "included")}
    # numbered vouchers of the period feed docs; void ones count as cancelled
    assert [x.number for x in sel.documents] == [
        "S0001", "S0002", "S0003", "S0004", "S0005", "S0006", "S0007"]
    assert {x.number for x in sel.documents
            if x.id in sel.cancelled_ids} == {"S0002", "S0003", "S0004"}
    # the quarter holds the later reversal too → excluded there, no exception
    q = gr.select([rev_later], gr.parse_period("2026-27-Q1"))
    assert q.included == [] and q.exceptions == []


def test_exception_kinds_for_parties_and_purchases():
    p = v(nature="purchase", number="P0001", party_name="Acme",
          party_registration_type="Regular", party_gstin=None,
          lines=[L(18, 100, igst=18)])
    p_ok = v(nature="purchase", number="P0002", party_invoice_no="AT/1",
             party_gstin=REG_MH, party_registration_type="Regular",
             lines=[L(18, 100, igst=18)])
    got = [(e["number"], e["kind"]) for e in
           gr.exceptions_list(gr.select([p, p_ok], MAY))]
    assert got == [("P0001", "purchase_without_invoice_no"),
                   ("P0001", "registered_party_without_gstin")]
    e = gr.exceptions_list(gr.select([p], MAY))[1]
    assert set(e) == {"voucher_id", "number", "type", "date", "kind",
                      "message", "treatment"}
    assert e["type"] == "purchase" and e["treatment"] == "included"


def test_doc_no_per_type():
    assert v(number="S1", external_invoice_no="BILL-7").doc_no == "BILL-7"
    assert v(number="S1").doc_no == "S1"
    assert v("credit_note", "CN0001").doc_no == "CN0001"
    assert v("purchase", "P1", party_invoice_no="AT/9").doc_no == "AT/9"
    assert v("purchase", "P1").doc_no is None


# --- GSTR-1 (C-C4) ---------------------------------------------------------------------
def _gstr1_month():
    s1 = v(number="S0001", party_name="Odisha Steel", party_gstin=REG_OD,
           place_of_supply="21", invoice_value=D("13900.00"),
           lines=[L(18, 10000, cgst=900, sgst=900, hsn="7208"),
                  L(5, 2000, cgst=50, sgst=50, hsn="1001")])
    s2 = v(number="S0002", party_name="Mumbai Co", party_gstin=REG_MH,
           place_of_supply="27", invoice_value=D("5900.00"),
           lines=[L(18, 5000, igst=900, hsn="7208")])
    # unregistered inter-state at EXACTLY ₹1,00,000 → B2CS
    s3 = v(number="S0003", place_of_supply="27", invoice_value=D("100000.00"),
           lines=[L(18, "84745.76", igst="15254.24", hsn="7208")])
    # ₹1,00,001 → B2CL
    s4 = v(number="S0004", place_of_supply="27", invoice_value=D("100001.00"),
           lines=[L(18, "84746.61", igst="15254.39", hsn="7208")])
    # unregistered intra-state of any value → B2CS
    s5 = v(number="S0005", place_of_supply="21", invoice_value=D("200000.00"),
           lines=[L(18, "169491.53", cgst="15254.24", sgst="15254.23",
                    hsn="7208")])
    s6 = v(number="S0006", place_of_supply="27", invoice_value=D("1180.00"),
           lines=[L(18, 1000, igst=180, hsn="7208")])
    s7 = v(number="S0007", place_of_supply="21",
           lines=[L(0, 500, hsn="0713")])                       # nil rated
    o = lambda s: Original(id=s.id, party_gstin=s.party_gstin,  # noqa: E731
                           place_of_supply=s.place_of_supply,
                           invoice_value=s.value, has_igst=gr._has_igst(s))
    cn1 = v("credit_note", "CN0001", party_gstin=REG_OD, party_name="Odisha Steel",
            place_of_supply="21", original=o(s1), original_invoice_no="S0001",
            original_invoice_date=date(2026, 5, 10),
            invoice_value=D("1180.00"),
            lines=[L(18, 1000, cgst=90, sgst=90, hsn="7208")])
    cn2 = v("credit_note", "CN0002", place_of_supply="27", original=o(s4),
            original_invoice_no="S0004", original_invoice_date=date(2026, 5, 10),
            lines=[L(18, 1000, igst=180, hsn="7208")])
    cn3 = v("credit_note", "CN0003", place_of_supply="27", original=o(s6),
            lines=[L(18, 500, igst=90, hsn="7208")])
    cn4 = v("credit_note", "CN0004", place_of_supply="21",        # typed original
            original_invoice_no="OLD-1", original_invoice_date=date(2026, 3, 1),
            lines=[L(18, 100, cgst=9, sgst=9, hsn="7208")])
    return [s1, s2, s3, s4, s5, s6, s7, cn1, cn2, cn3, cn4]


def test_gstr1_sections_hand_computed():
    out = gr.gstr1(gr.select(_gstr1_month(), MAY), company_state=ST)
    sec, tot = out["sections"], out["totals"]

    # b2b: S0001 at 18% and 5% (intra), S0002 at 18% (inter)
    assert [(r["invoice_no"], r["rate"], r["taxable"], r["igst"], r["cgst"],
             r["sgst"], r["invoice_value"], r["reverse_charge"])
            for r in sec["b2b"]] == [
        ("S0001", D(5), D("2000.00"), D("0.00"), D("50.00"), D("50.00"),
         D("13900.00"), "N"),
        ("S0001", D(18), D("10000.00"), D("0.00"), D("900.00"), D("900.00"),
         D("13900.00"), "N"),
        ("S0002", D(18), D("5000.00"), D("900.00"), D("0.00"), D("0.00"),
         D("5900.00"), "N")]
    assert sec["b2b"][0]["gstin"] == REG_OD
    assert sec["b2b"][2]["place_of_supply"] == "27"

    # b2cl: only S0004 (₹1,00,001); S0003 at exactly ₹1,00,000 stays B2CS
    assert [(r["invoice_no"], r["taxable"], r["igst"]) for r in sec["b2cl"]] \
        == [("S0004", D("84746.61"), D("15254.39"))]

    # b2cs per (POS, rate):
    #  21/18: S0005 169491.53 / 15254.24 / 15254.23 − CN0004 100/9/9
    #  27/18: S0003 84745.76 + S0006 1000 − CN0003 500 = 85245.76;
    #         IGST 15254.24 + 180 − 90 = 15344.24
    assert [(r["type"], r["place_of_supply"], r["rate"], r["taxable"],
             r["igst"], r["cgst"], r["sgst"]) for r in sec["b2cs"]] == [
        ("OE", "21", D(18), D("169391.53"), D("0.00"), D("15245.24"),
         D("15245.23")),
        ("OE", "27", D(18), D("85245.76"), D("15344.24"), D("0.00"),
         D("0.00"))]

    # cdnr (registered) vs cdnur (original was B2CL)
    assert [(r["gstin"], r["note_no"], r["note_type"], r["original_invoice_no"],
             r["taxable"], r["cgst"], r["sgst"]) for r in sec["cdnr"]] == [
        (REG_OD, "CN0001", "C", "S0001", D("1000.00"), D("90.00"),
         D("90.00"))]
    assert [(r["ur_type"], r["note_no"], r["taxable"], r["igst"])
            for r in sec["cdnur"]] == [("B2CL", "CN0002", D("1000.00"),
                                        D("180.00"))]

    # exemp: S0007 nil-rated intra-state to unregistered
    assert [(r["description"], r["nil_rated"]) for r in sec["exemp"]] == [
        ("Inter-State supplies to registered persons", D("0")),
        ("Intra-State supplies to registered persons", D("0")),
        ("Inter-State supplies to unregistered persons", D("0")),
        ("Intra-State supplies to unregistered persons", D("500.00"))]

    # totals: overall = b2b + b2cl + b2cs − cdnr − cdnur
    #  taxable 17000 + 84746.61 + 254637.29 − 1000 − 1000 = 354383.90
    #  igst 900 + 15254.39 + 15344.24 − 180 = 31318.63
    #  cgst 950 + 15245.24 − 90 = 16105.24; sgst 950 + 15245.23 − 90 = 16105.23
    assert tot["b2b"] == {"taxable": D("17000.00"), "igst": D("900.00"),
                          "cgst": D("950.00"), "sgst": D("950.00"),
                          "cess": D("0.00")}
    assert tot["b2cs"]["taxable"] == D("254637.29")
    assert tot["overall"] == {"taxable": D("354383.90"), "igst": D("31318.63"),
                              "cgst": D("16105.24"), "sgst": D("16105.23"),
                              "cess": D("0.00")}
    assert tot["exemp"]["taxable"] == D("500.00")

    # 3B 3.1(a) agrees with GSTR-1's overall; 3.1(c) is the nil-rated supply
    b = gr.gstr3b(gr.select(_gstr1_month(), MAY), company_state=ST)
    assert b["3_1"]["a"] == tot["overall"]
    assert b["3_1"]["c"] == {"taxable": D("500.00")}


def test_b2cl_threshold_edge_values():
    assert gr.B2CL_THRESHOLD == D("100000.00")
    kw = dict(party_gstin=None, inter=True)
    assert not gr.is_b2cl_invoice(invoice_value=D("100000.00"), **kw)
    assert gr.is_b2cl_invoice(invoice_value=D("100000.01"), **kw)
    assert gr.is_b2cl_invoice(invoice_value=D("100001"), **kw)
    assert not gr.is_b2cl_invoice(invoice_value=D("500000"), party_gstin=None,
                                  inter=False)
    assert not gr.is_b2cl_invoice(invoice_value=D("500000"), party_gstin=REG_MH,
                                  inter=True)


def test_inter_state_falls_back_to_igst_when_pos_unknown():
    s = v(place_of_supply=None, lines=[L(18, 100, igst=18)])
    assert gr.outward_inter(s, ST)
    assert not gr.outward_inter(v(place_of_supply=None,
                                  lines=[L(18, 100, cgst=9, sgst=9)]), ST)
    assert gr.outward_inter(v(place_of_supply="27"), ST)


def test_hsn_summary_b2b_b2c_split_and_notes_net_off():
    h1 = v(number="S1", party_gstin=REG_OD, place_of_supply="21",
           item_names={("7208", D(18)): ("TMT Bar",)},
           lines=[L(18, 1000, cgst=90, sgst=90, hsn="7208", qty=D(10),
                    uqc="KGS")])
    h2 = v(number="S2", place_of_supply="21",
           item_names={("7208", D(18)): ("TMT Bar",)},
           lines=[L(18, 500, cgst=45, sgst=45, hsn="7208", qty=D(5),
                    uqc="KGS")])
    h3 = v(number="S3", party_gstin=REG_OD, place_of_supply="21",
           item_names={("7208", D(18)): ("Angle",)},
           lines=[L(18, 2000, cgst=180, sgst=180, hsn="7208", qty=D(20),
                    uqc="KGS")])
    cn = v("credit_note", "CN1", party_gstin=REG_OD, place_of_supply="21",
           item_names={("7208", D(18)): ("TMT Bar",)},
           lines=[L(18, 100, cgst=9, sgst=9, hsn="7208", qty=D(1), uqc="KGS")])
    h4 = v(number="S4", place_of_supply="21", lines=[L(5, 200, cgst=5, sgst=5)])
    sel = gr.select([h1, h2, h3, cn, h4], MAY)
    s = gr.gstr1(sel, company_state=ST)["sections"]
    # b2b: (1000 + 2000 − 100) = 2900; qty 10 + 20 − 1 = 29; tax 261 + 261
    assert s["hsn_b2b"] == [{
        "hsn": "7208", "description": "", "uqc": "KGS",
        "total_qty": D("29.000"), "total_value": D("3422.00"), "rate": D(18),
        "taxable": D("2900.00"), "igst": D("0.00"), "cgst": D("261.00"),
        "sgst": D("261.00"), "cess": D("0.00")}]
    # b2c: the TMT bar line (one item → its name) and the blank-HSN line
    assert [(r["hsn"], r["description"], r["rate"], r["total_qty"],
             r["taxable"], r["total_value"]) for r in s["hsn_b2c"]] == [
        ("7208", "TMT Bar", D(18), D("5.000"), D("500.00"), D("590.00")),
        (None, "", D(5), D("0.000"), D("200.00"), D("210.00"))]
    assert [(e["number"], e["kind"]) for e in gr.exceptions_list(sel)] == [
        ("S4", "missing_hsn")]


def test_docs_with_cancelled_and_series_order():
    ids = {}
    vs = []
    for num, kw in (("S0009", {}), ("S0010", {"status": "cancelled"}),
                    ("S0011", {"is_correction": True}),
                    ("S0012", {"reversal_date": date(2026, 5, 31)})):
        x = v(number=num, lines=[L(18, 10, cgst="0.90", sgst="0.90")], **kw)
        ids[num] = x.id
        vs.append(x)
    vs.append(v("credit_note", "CN0001", lines=[L(18, 1, cgst="0.09",
                                                   sgst="0.09")]))
    vs.append(v("purchase", "P0001", party_invoice_no="X",
                lines=[L(18, 1, igst="0.18")]))
    docs = gr.gstr1(gr.select(vs, MAY), company_state=ST)["sections"]["docs"]
    assert docs == [
        {"nature": "Invoices for outward supply", "from": "S0009",
         "to": "S0012", "total": 4, "cancelled": 3},
        {"nature": "Credit note", "from": "CN0001", "to": "CN0001",
         "total": 1, "cancelled": 0}]


# --- GSTR-3B (C-C5) ---------------------------------------------------------------------
def test_gstr3b_net_of_notes_and_inward():
    vs = [
        v(number="S1", place_of_supply="27", lines=[L(18, 10000, igst=1800)]),
        v(number="S2", place_of_supply="21",
          lines=[L(12, 5000, cgst=300, sgst=300), L(0, 700)]),
        v("credit_note", "CN1", place_of_supply="27",
          lines=[L(18, 2000, igst=360)]),
        v("credit_note", "CN2", place_of_supply="21", lines=[L(0, 100)]),
        v("purchase", "P1", party_gstin=REG_MH, party_invoice_no="A",
          lines=[L(18, 6000, igst=1080)]),
        v("purchase", "P2", party_gstin=REG_OD, party_invoice_no="B",
          lines=[L(5, 4000, cgst=100, sgst=100)]),
        v("debit_note", "DN1", party_gstin=REG_MH,
          lines=[L(18, 1000, igst=180)]),
        v("purchase", "P3", party_gstin=REG_MH, party_invoice_no="C",
          lines=[L(0, 300)]),                                   # inter (27)
        v("purchase", "P4", party_state_code="21", party_invoice_no="D",
          lines=[L(0, 200)]),                                   # intra
        v("debit_note", "DN2", party_state_code="21", lines=[L(0, 50)]),
    ]
    b = gr.gstr3b(gr.select(vs, MAY), company_state=ST)
    # 3.1(a): taxable 10000 + 5000 − 2000 = 13000; IGST 1800 − 360 = 1440
    assert b["3_1"]["a"] == {"taxable": D("13000.00"), "igst": D("1440.00"),
                             "cgst": D("300.00"), "sgst": D("300.00"),
                             "cess": D("0.00")}
    assert b["3_1"]["c"] == {"taxable": D("600.00")}            # 700 − 100
    assert b["3_1"]["b"]["taxable"] == 0 and b["3_1"]["d"]["igst"] == 0
    assert b["3_1"]["e"] == {"taxable": D("0")}
    # 4A(5): IGST 1080 − 180 = 900; CGST/SGST 100
    assert b["4"]["a5"] == {"igst": D("900.00"), "cgst": D("100.00"),
                            "sgst": D("100.00"), "cess": D("0.00")}
    assert b["4"]["net"] == b["4"]["a5"]
    assert all(x == 0 for x in b["4"]["b2"].values())
    assert b["5"] == {"inter": D("300.00"), "intra": D("150.00")}
    assert b["itc_basis"] == "books"
    # 6.1: IGST 1440 − 900 = 540 cash; CGST 300 − 100 = 200; SGST 200
    heads = {h["head"]: h for h in b["6_1"]["heads"]}
    assert [h["head"] for h in b["6_1"]["heads"]] == ["IGST", "CGST", "SGST",
                                                      "Cess"]
    assert heads["IGST"]["cash"] == D("540.00")
    assert heads["CGST"]["cash"] == D("200.00")
    assert heads["SGST"]["cash"] == D("200.00")


def _by_head(rows):
    return {r["head"]: r for r in rows}


def test_set_off_igst_credit_spills_to_cgst_then_sgst():
    rows = _by_head(gr.set_off(
        {"igst": D(1000), "cgst": D(500), "sgst": D(500), "cess": D(0)},
        {"igst": D(1800), "cgst": D(0), "sgst": D(0), "cess": D(0)}))
    # IGST 1000 by IGST; 800 left → CGST 500, then SGST 300; SGST 200 cash
    assert rows["IGST"]["paid_by"]["igst"] == D("1000.00")
    assert rows["CGST"]["paid_by"]["igst"] == D("500.00")
    assert rows["SGST"]["paid_by"]["igst"] == D("300.00")
    assert [rows[h]["cash"] for h in ("IGST", "CGST", "SGST")] == [
        D("0.00"), D("0.00"), D("200.00")]
    assert all(rows[h]["carry_forward"] == 0 for h in rows)


def test_set_off_cgst_and_sgst_credit_pay_igst():
    rows = _by_head(gr.set_off(
        {"igst": D(1000), "cgst": D(200), "sgst": D(200)},
        {"igst": D(0), "cgst": D(1000), "sgst": D(300)}))
    # CGST credit: CGST 200, then IGST 800; SGST credit: SGST 200, IGST 100
    assert rows["IGST"]["paid_by"] == {"igst": D("0.00"), "cgst": D("800.00"),
                                       "sgst": D("100.00"), "cess": D("0.00")}
    assert rows["IGST"]["cash"] == D("100.00")
    assert rows["CGST"]["paid_by"]["cgst"] == D("200.00")
    assert rows["SGST"]["paid_by"]["sgst"] == D("200.00")
    assert all(rows[h]["carry_forward"] == 0 for h in rows)


def test_set_off_carry_forward_and_no_cross_cgst_sgst():
    rows = _by_head(gr.set_off(
        {"igst": D(0), "cgst": D(100), "sgst": D(100), "cess": D(0)},
        {"igst": D(50), "cgst": D(500), "sgst": D(50), "cess": D(10)}))
    # IGST 50 → CGST; CGST credit pays the other 50, 450 carried forward;
    # SGST 100 − 50 = 50 in cash (CGST never pays SGST); cess 10 carried
    assert rows["CGST"]["paid_by"]["igst"] == D("50.00")
    assert rows["CGST"]["paid_by"]["cgst"] == D("50.00")
    assert rows["SGST"]["paid_by"] == {"igst": D("0.00"), "cgst": D("0.00"),
                                       "sgst": D("50.00"), "cess": D("0.00")}
    assert rows["SGST"]["cash"] == D("50.00")
    assert rows["CGST"]["carry_forward"] == D("450.00")
    assert rows["Cess"]["carry_forward"] == D("10.00")
    assert rows["IGST"]["carry_forward"] == D("0.00")


def test_set_off_negative_figures_count_as_zero():
    rows = _by_head(gr.set_off({"igst": D(-500), "cgst": D(100)},
                               {"igst": D(-20), "cgst": D(30)}))
    assert rows["IGST"]["liability"] == D("-500.00")
    assert rows["IGST"]["cash"] == D("0.00")
    assert rows["CGST"]["cash"] == D("70.00")
    assert rows["IGST"]["carry_forward"] == D("0.00")


# --- registers (C-C6) ------------------------------------------------------------------
def test_registers_rows_notes_negative_and_filters():
    party = uuid.uuid4()
    vs = [
        v("purchase", "P1", party_ledger_id=party, party_name="Acme",
          party_gstin=REG_MH, party_invoice_no="AT/1", place_of_supply="21",
          lines=[L(18, 6000, igst=1080, hsn="7208"),
                 L(18, 1000, igst=180, hsn="7209"),
                 L(5, 400, igst=20)]),
        v("debit_note", "DN1", date(2026, 5, 12), party_ledger_id=party,
          party_name="Acme", lines=[L(18, 1000, igst=180)]),
        v("purchase", "P2", date(2026, 5, 13), party_invoice_no="Z", lines=[L(12, 100, cgst=6,
                                                             sgst=6)]),
        v(number="S1", lines=[L(18, 50, cgst="4.50", sgst="4.50")]),
    ]
    sel = gr.select(vs, MAY)
    reg = gr.register(sel, "input")
    # P1 at 18% (two HSN lines summed) and 5%; DN1 negative; P2
    assert [(r["number"], r["rate"], r["taxable"], r["igst"], r["total"])
            for r in reg["rows"]] == [
        ("P1", D(5), D("400.00"), D("20.00"), D("420.00")),
        ("P1", D(18), D("7000.00"), D("1260.00"), D("8260.00")),
        ("DN1", D(18), D("-1000.00"), D("-180.00"), D("-1180.00")),
        ("P2", D(12), D("100.00"), D("0.00"), D("112.00"))]
    assert reg["rows"][1]["invoice_no"] == "AT/1"
    assert reg["totals"] == {"taxable": D("6500.00"), "igst": D("1100.00"),
                             "cgst": D("6.00"), "sgst": D("6.00"),
                             "cess": D("0.00"), "total": D("7612.00")}
    only = gr.register(sel, "input", party_ledger_id=party, gst_rate=D("18"))
    assert [r["number"] for r in only["rows"]] == ["P1", "DN1"]
    assert only["totals"]["taxable"] == D("6000.00")
    out = gr.register(sel, "output")
    assert [r["number"] for r in out["rows"]] == ["S1"]


# --- quarterly = sum of its months -------------------------------------------------------
def test_quarter_sums_its_three_months():
    vs = [v(number=f"S{m}", day=date(2026, m, 15), place_of_supply="27",
            lines=[L(18, 1000 * m, igst=180 * m)]) for m in (4, 5, 6)]
    vs += [v("purchase", f"P{m}", day=date(2026, m, 3), party_invoice_no="x",
             lines=[L(18, 500, cgst=45, sgst=45)]) for m in (4, 5, 6)]
    vs.append(v(number="S7", day=date(2026, 7, 1), place_of_supply="27",
                lines=[L(18, 99999, igst=1)]))                  # next quarter
    q = gr.parse_period("2026-27-Q1")
    qb = gr.gstr3b(gr.select(vs, q), company_state=ST)
    q1 = gr.gstr1(gr.select(vs, q), company_state=ST)["totals"]["overall"]
    months = [gr.parse_period(f"2026-0{m}") for m in (4, 5, 6)]
    sum_a, sum_1, sum_itc = gr._zero(), gr._zero(), {h: D(0) for h in gr.HEADS}
    for p in months:
        sel = gr.select(vs, p)
        gr._add(sum_a, gr.gstr3b(sel, company_state=ST)["3_1"]["a"])
        gr._add(sum_1, gr.gstr1(sel, company_state=ST)["totals"]["overall"])
        for h in gr.HEADS:
            sum_itc[h] += gr.gstr3b(sel, company_state=ST)["4"]["a5"][h]
    assert qb["3_1"]["a"] == sum_a == q1 == sum_1
    assert qb["3_1"]["a"]["taxable"] == D("15000.00")
    assert qb["4"]["a5"] == sum_itc
    assert qb["4"]["a5"]["cgst"] == D("135.00")
