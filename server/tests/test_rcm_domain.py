"""Plan 0018 E1 — inward reverse charge in the pure domain: composer postings
(contract E-C3, incl. the ₹10,000 GTA example), the RCM ledgers' tally, the
3B 3.1(d) / 4(a3) / a5 / net / 6.1 numbers (E-C7) by hand, the registers' flag,
the ``rcm_supplier_forward_charge`` exception and the reconciliation flag.
No DB."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain import gst_detail as gd
from app.domain import gst_recon as g
from app.domain import gst_returns as gr
from app.domain import notes as nt
from app.domain.manual_entry import (EntryError, EntryFacts, LedgerFact,
                                     ItemFact, compose, parse_intent)

from test_manual_entry import SYSTEM, _balanced, _rows

D = Decimal
FY = str(uuid.uuid4())
VT = uuid.uuid4()
GTA = LedgerFact(uuid.uuid4(), "GTA Movers", "supplier", "27",
                 reverse_charge_default=True)
ADVOCATE = LedgerFact(uuid.uuid4(), "Advocate", "supplier", "29")
CUSTOMER = LedgerFact(uuid.uuid4(), "Acme Traders", "customer", "27")
PURCHASE_5 = LedgerFact(uuid.uuid4(), "Purchase GST 5%", "nominal")


def _facts(slots, **kw):
    kw.setdefault("nominal", PURCHASE_5)
    kw.setdefault("nominal_name", "Purchase GST 5%")
    kw.setdefault("system", SYSTEM)
    return EntryFacts(fy_start=date(2026, 4, 1), fy_end=date(2027, 3, 31),
                      fy_label="2026-27", company_state_code="27",
                      voucher_type_id=VT, voucher_type_name="Purchase",
                      slots=slots, **kw)


def _purchase(party=GTA, **kw):
    raw = {"type": "purchase", "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(party.id), "taxable_value": "10000.00",
           "gst_rate": "5", "place_of_supply": "auto"}
    raw.update(kw)
    return raw


# --- composer (E-C3) ----------------------------------------------------------------
def test_gta_example_supplier_default_posts_rcm_heads():
    """Intra-state GTA freight 10,000 @5% under RCM (the contract example)."""
    p = compose(parse_intent(_purchase()), _facts({"party": GTA}))
    _balanced(p)
    assert _rows(p) == [
        ("nominal", "Purchase GST 5%", "10000.00", "0.00"),
        ("tax", "Input CGST (RCM)", "250.00", "0.00"),
        ("tax", "Input SGST (RCM)", "250.00", "0.00"),
        ("tax", "Output CGST (RCM)", "0.00", "250.00"),
        ("tax", "Output SGST (RCM)", "0.00", "250.00"),
        ("party", "GTA Movers", "0.00", "10000.00")]
    # the company has none of the RCM ledgers yet → created on first use
    assert all(x["will_create"] for x in p["lines"] if x["role"] == "tax")
    assert p["tax"]["reverse_charge"] is True
    assert p["tax"]["invoice_total"] == "10000.00"
    assert p["tax"]["cgst"] == p["tax"]["sgst"] == "250.00"
    assert p["gst"]["reverse_charge"] is True
    # the GST lines carry the tax even under RCM
    assert [(x["taxable_value"], x["cgst"], x["sgst"])
            for x in p["gst"]["lines"]] == [("10000.00", "250.00", "250.00")]
    assert "this supplier is usually under reverse charge" \
        not in p["gst_warnings"]


def test_rcm_uses_existing_system_ledgers_and_the_gst_name():
    known = LedgerFact(uuid.uuid4(), "Input CGST (RCM)", "tax")
    facts = _facts({"party": GTA},
                   system={**SYSTEM, "INPUT_CGST_RCM": known},
                   system_names={"OUTPUT_CGST_RCM": "Output CGST (RCM) (GST)"})
    p = compose(parse_intent(_purchase()), facts)
    by_name = {x["ledger_name"]: x for x in p["lines"]}
    assert by_name["Input CGST (RCM)"]["ledger_id"] == str(known.id)
    assert by_name["Input CGST (RCM)"]["will_create"] is False
    assert by_name["Output CGST (RCM) (GST)"]["will_create"] is True


def test_rcm_inter_state_and_round_off_on_taxable_only():
    p = compose(parse_intent(_purchase(
        ADVOCATE, taxable_value="999.60", gst_rate="18",
        reverse_charge=True)), _facts({"party": ADVOCATE}))
    _balanced(p)
    # IGST 179.93 is the company's to pay; the supplier is owed 999.60 → 1,000
    assert _rows(p) == [
        ("nominal", "Purchase GST 5%", "999.60", "0.00"),
        ("tax", "Input IGST (RCM)", "179.93", "0.00"),
        ("tax", "Output IGST (RCM)", "0.00", "179.93"),
        ("round_off", "Round Off", "0.40", "0.00"),
        ("party", "Advocate", "0.00", "1000.00")]
    assert p["tax"]["round_off"] == "0.40"
    assert p["tax"]["invoice_total"] == "1000.00"


def test_explicit_false_from_rcm_supplier_is_forward_with_a_warning():
    p = compose(parse_intent(_purchase(reverse_charge=False)),
                _facts({"party": GTA}))
    assert p["tax"]["reverse_charge"] is False
    assert [x[1] for x in _rows(p) if x[0] == "tax"] == ["Input CGST",
                                                         "Input SGST"]
    assert p["tax"]["invoice_total"] == "10500.00"
    assert "this supplier is usually under reverse charge" in p["gst_warnings"]


def test_forward_supplier_omitted_flag_stays_forward():
    p = compose(parse_intent(_purchase(ADVOCATE)),
                _facts({"party": ADVOCATE}))
    assert p["tax"]["reverse_charge"] is False and p["gst_warnings"] == []


def test_items_under_rcm():
    item = ItemFact(uuid.uuid4(), "Freight", "NOS", D("5"), "9965")
    raw = {"type": "purchase", "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(GTA.id), "place_of_supply": "auto",
           "items": [{"stock_item_id": str(item.id), "qty": "2",
                      "rate": "2500"}]}
    p = compose(parse_intent(raw), _facts(
        {"party": GTA}, item_facts={item.id: item},
        nominals={D("5"): PURCHASE_5}, nominal_names={D("5"): "x"}))
    _balanced(p)
    assert p["tax"]["invoice_total"] == "5000.00"
    assert [r for r in _rows(p) if r[0] == "tax"] == [
        ("tax", "Input CGST (RCM)", "125.00", "0.00"),
        ("tax", "Input SGST (RCM)", "125.00", "0.00"),
        ("tax", "Output CGST (RCM)", "0.00", "125.00"),
        ("tax", "Output SGST (RCM)", "0.00", "125.00")]


@pytest.mark.parametrize("etype", ["sales", "credit_note"])
def test_rcm_on_sales_side_is_refused(etype):
    raw = {"type": etype, "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(CUSTOMER.id), "taxable_value": "100.00",
           "gst_rate": "18", "reverse_charge": True,
           "note_reason": "other", "original_invoice_no": "S1",
           "original_invoice_date": "2026-05-01"}
    with pytest.raises(EntryError, match="reverse charge on sales is not "
                                         "supported"):
        parse_intent(raw)
    raw["reverse_charge"] = False                 # false is fine
    assert parse_intent(raw).reverse_charge is None


def test_reverse_charge_must_be_a_bool():
    with pytest.raises(EntryError, match="reverse_charge must be true or "
                                         "false"):
        parse_intent(_purchase(reverse_charge="yes"))


def _original(rcm: bool) -> nt.OriginalFacts:
    return nt.OriginalFacts(
        id=uuid.uuid4(), number="P0001", nature="purchase",
        date=date(2026, 5, 2), invoice_no="G/1",
        invoice_date=date(2026, 5, 1), place_of_supply="27",
        split="cgst_sgst", party_ledger_id=GTA.id,
        rates={D("5"): nt.Amounts(D("10000"), D(0), D("250"), D("250"))},
        reverse_charge=rcm)


def _debit_note(**kw):
    raw = {"type": "debit_note", "fy_id": FY, "date": "2026-05-10",
           "party_ledger_id": str(GTA.id), "taxable_value": "1000.00",
           "gst_rate": "5", "note_reason": "price_change",
           "against_voucher_id": str(uuid.uuid4())}
    raw.update(kw)
    return raw


def test_debit_note_follows_its_invoice_and_mirrors_the_heads():
    p = compose(parse_intent(_debit_note()),
                _facts({"party": GTA}, original=_original(True)))
    _balanced(p)
    assert _rows(p) == [
        ("party", "GTA Movers", "1000.00", "0.00"),
        ("nominal", "Purchase GST 5%", "0.00", "1000.00"),
        ("tax", "Input CGST (RCM)", "0.00", "25.00"),
        ("tax", "Input SGST (RCM)", "0.00", "25.00"),
        ("tax", "Output CGST (RCM)", "25.00", "0.00"),
        ("tax", "Output SGST (RCM)", "25.00", "0.00")]
    # a forward-charge invoice's note is forward, whatever the supplier default
    p = compose(parse_intent(_debit_note()),
                _facts({"party": GTA}, original=_original(False)))
    assert p["tax"]["reverse_charge"] is False


def test_debit_note_with_a_different_flag_is_refused():
    with pytest.raises(EntryError, match="a debit note follows its "
                                         "invoice's reverse charge"):
        compose(parse_intent(_debit_note(reverse_charge=False)),
                _facts({"party": GTA}, original=_original(True)))


# --- tally (E-C2) ----------------------------------------------------------------
def test_tally_counts_rcm_input_heads_as_purchase_tax():
    rows = [("Purchase GST 5%", None, D("10000"), D(0)),
            ("Input CGST (RCM)", "INPUT_CGST_RCM", D("250"), D(0)),
            ("Input SGST (RCM)", "INPUT_SGST_RCM", D("250"), D(0)),
            ("Output CGST (RCM)", "OUTPUT_CGST_RCM", D(0), D("250")),
            ("Output SGST (RCM)", "OUTPUT_SGST_RCM", D(0), D("250")),
            ("GTA Movers", None, D(0), D("10000"))]
    taxable, cgst, sgst, igst = gd.tally_ledger_lines("purchase", rows)
    assert taxable == {D("5"): D("10000")}
    assert (cgst, sgst, igst) == (D("250"), D("250"), D(0))
    # on a sales voucher the Output (RCM) heads are not sales tax
    _, c, s, _ = gd.tally_ledger_lines("sales", rows)
    assert c == s == 0


# --- 3B (E-C7) ---------------------------------------------------------------------
ST = "21"
MAY = gr.parse_period("2026-05")


def v(nature, number, *, lines, **kw):
    return gr.GstVoucher(id=uuid.uuid4(), nature=nature, number=number,
                         date=date(2026, 5, 10), status="posted",
                         lines=tuple(lines), **kw)


def L(rate, taxable, igst="0", cgst="0", sgst="0"):
    return gr.Line(gst_rate=D(rate), taxable=D(taxable), igst=D(igst),
                   cgst=D(cgst), sgst=D(sgst))


def _mixed():
    return [
        v("sales", "S1", place_of_supply="21",
          lines=[L(18, 20000, cgst=1800, sgst=1800)]),
        v("purchase", "P1", party_invoice_no="A",
          lines=[L(18, 10000, igst=1800)]),
        v("purchase", "P2", party_invoice_no="G1", reverse_charge=True,
          lines=[L(5, 10000, cgst=250, sgst=250)]),
        v("purchase", "P3", party_invoice_no="L1", reverse_charge=True,
          lines=[L(18, 4000, igst=720)]),
        v("debit_note", "DN1", reverse_charge=True,
          lines=[L(18, 1000, igst=180)]),
        v("debit_note", "DN2", lines=[L(18, 500, igst=90)]),
    ]


def test_gstr3b_mixed_forward_and_rcm_by_hand():
    b = gr.gstr3b(gr.select(_mixed(), MAY), company_state=ST)
    # 3.1(d): 10,000 + 4,000 − 1,000; IGST 720 − 180; CGST / SGST 250
    assert b["3_1"]["d"] == {"taxable": D("13000.00"), "igst": D("540.00"),
                             "cgst": D("250.00"), "sgst": D("250.00"),
                             "cess": D("0.00")}
    # 3.1(a) is outward only
    assert b["3_1"]["a"]["taxable"] == D("20000.00")
    assert b["4"]["a3"] == {"igst": D("540.00"), "cgst": D("250.00"),
                            "sgst": D("250.00"), "cess": D("0.00")}
    # a5 excludes RCM: 1,800 − 90
    assert b["4"]["a5"] == {"igst": D("1710.00"), "cgst": D("0.00"),
                            "sgst": D("0.00"), "cess": D("0.00")}
    # net = a3 + a5 − b2
    assert b["4"]["net"] == {"igst": D("2250.00"), "cgst": D("250.00"),
                             "sgst": D("250.00"), "cess": D("0.00")}
    heads = {h["head"]: h for h in b["6_1"]["heads"]}
    # forward liability CGST 1,800 / SGST 1,800. IGST credit 2,250 → CGST
    # 1,800, then SGST 450; SGST credit 250 → SGST; SGST 1,100 in cash; the
    # CGST credit 250 is left (CGST never pays SGST).
    assert heads["CGST"]["liability"] == D("1800.00")
    assert heads["CGST"]["paid_by"]["igst"] == D("1800.00")
    assert heads["CGST"]["cash"] == D("0.00")
    assert heads["CGST"]["carry_forward"] == D("250.00")
    assert heads["SGST"]["paid_by"]["igst"] == D("450.00")
    assert heads["SGST"]["paid_by"]["sgst"] == D("250.00")
    assert heads["SGST"]["cash"] == D("1100.00")
    assert heads["IGST"]["liability"] == D("0.00")
    assert heads["IGST"]["carry_forward"] == D("0.00")
    # the RCM tax is paid in cash, apart
    assert {h: heads[h]["rcm"] for h in heads} == {
        "IGST": {"liability": D("540.00"), "cash": D("540.00")},
        "CGST": {"liability": D("250.00"), "cash": D("250.00")},
        "SGST": {"liability": D("250.00"), "cash": D("250.00")},
        "Cess": {"liability": D("0.00"), "cash": D("0.00")}}


def test_reconciliation_basis_replaces_a5_only():
    b = gr.gstr3b(gr.select(_mixed(), MAY), company_state=ST,
                  itc={"igst": D("1000"), "cgst": D(0), "sgst": D(0),
                       "cess": D(0)})
    assert b["4"]["a3"]["igst"] == D("540.00")
    assert b["4"]["a5"]["igst"] == D("1000.00")
    assert b["4"]["net"]["igst"] == D("1540.00")
    assert b["itc_basis"] == "reconciliation"


def test_register_rows_carry_the_flag_and_tax_inclusive_total():
    reg = gr.register(gr.select(_mixed(), MAY), "input")
    rows = {r["number"]: r for r in reg["rows"]}
    assert rows["P2"]["reverse_charge"] is True
    assert rows["P1"]["reverse_charge"] is False
    assert rows["P2"]["total"] == D("10500.00")      # taxable + taxes
    assert rows["DN1"]["total"] == D("-1180.00")


def test_exception_for_rcm_supplier_booked_forward():
    vs = [v("purchase", "P9", party_invoice_no="X", party_name="GTA Movers",
            party_reverse_charge_default=True, lines=[L(5, 100, cgst=2.5,
                                                         sgst=2.5)]),
          v("purchase", "P10", party_invoice_no="Y",
            party_reverse_charge_default=True, reverse_charge=True,
            lines=[L(5, 100, cgst=2.5, sgst=2.5)])]
    exc = gr.exceptions_list(gr.select(vs, MAY))
    kinds = [(e["number"], e["kind"], e["treatment"]) for e in exc]
    assert kinds == [("P9", gr.RCM_SUPPLIER_FORWARD, gr.INCLUDED)]


# --- reconciliation (E-C7) ------------------------------------------------------------
GSTIN = "27AAKCS1234M1Z3"


def _portal(rcm, no="G1", row=1):
    return g.PortalInvoice(row_no=row, doc_type="invoice",
                           supplier_gstin=GSTIN, doc_no=no,
                           doc_date=date(2026, 5, 2), reverse_charge=rcm,
                           lines=(g.Line(rate=D(5), taxable=D(10000),
                                         cgst=D(250), sgst=D(250)),))


def _book(rcm, no="G1"):
    return g.BookDoc(voucher_id=uuid.uuid4(), nature="purchase",
                     date=date(2026, 5, 2), gstin=GSTIN, invoice_no=no,
                     number="P1", reverse_charge=rcm,
                     lines=(g.Line(rate=D(5), taxable=D(10000), cgst=D(250),
                                   sgst=D(250)),))


def test_rcm_mismatch_flag_without_changing_the_outcome():
    [r] = g.match([_portal(True)], [_book(False)])
    assert r.outcome == g.MATCHED and g.RCM_MISMATCH in r.flags
    [r] = g.match([_portal(True)], [_book(True)])
    assert r.outcome == g.MATCHED and g.RCM_MISMATCH not in r.flags


def test_eligible_for_3b_leaves_rcm_books_out():
    results = g.match([_portal(True, "G1", 1), _portal(False, "F1", 2)],
                      [_book(True, "G1"), _book(False, "F1")])
    all_ = g.summary(results, {}, {})["eligible"]
    fwd = g.summary(results, {}, {}, forward_only=True)["eligible"]
    assert all_["cgst"] == D("500.00")
    assert fwd["cgst"] == D("250.00")
