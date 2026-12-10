"""Plan 0018 E3 — ad-valorem cess in the pure domain (contract E-C1…E-C3,
E-C7): composer postings (incl. the 28% + 12% cess sale), item-line rates, RCM
cess heads, note limits and clamp with cess, the cess derivation, 3B cess
set-off (cess only against cess) and GSTR-1 columns. No DB."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain import gst_detail as gd
from app.domain import gst_returns as gr
from app.domain import notes as nt
from app.domain import stock as sd
from app.domain.manual_entry import (CESS_PER_ITEM, EntryError, EntryFacts,
                                     ItemFact, LedgerFact, compose,
                                     parse_intent)

from test_manual_entry import SYSTEM, _balanced, _rows

D = Decimal
FY = str(uuid.uuid4())
VT = uuid.uuid4()
CUSTOMER = LedgerFact(uuid.uuid4(), "Acme Traders", "customer", "27")
SUPPLIER = LedgerFact(uuid.uuid4(), "Motor Co", "supplier", "27")
GTA = LedgerFact(uuid.uuid4(), "GTA Movers", "supplier", "27",
                 reverse_charge_default=True)
SALES_28 = LedgerFact(uuid.uuid4(), "Sales GST 28%", "nominal")
CAR = ItemFact(uuid.uuid4(), "Car", "NOS", D("28"), "8703", cess_rate=D("12"))
TYRE = ItemFact(uuid.uuid4(), "Tyre", "NOS", D("28"), "4011")


def _facts(slots, **kw):
    kw.setdefault("nominal", SALES_28)
    kw.setdefault("nominal_name", "Sales GST 28%")
    kw.setdefault("system", SYSTEM)
    return EntryFacts(fy_start=date(2026, 4, 1), fy_end=date(2027, 3, 31),
                      fy_label="2026-27", company_state_code="27",
                      voucher_type_id=VT, voucher_type_name="Sales",
                      slots=slots, **kw)


def _money(etype="sales", party=CUSTOMER, **kw):
    raw = {"type": etype, "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(party.id), "taxable_value": "100000.00",
           "gst_rate": "28", "cess_rate": "12", "place_of_supply": "auto"}
    raw.update(kw)
    return raw


def test_28_plus_12_cess_sale_intra():
    """1,00,000 taxable intra-state → CGST 14,000, SGST 14,000, cess 12,000,
    total 1,40,000 (the contract example)."""
    p = compose(parse_intent(_money()), _facts({"party": CUSTOMER}))
    _balanced(p)
    assert _rows(p) == [
        ("party", "Acme Traders", "140000.00", "0.00"),
        ("nominal", "Sales GST 28%", "0.00", "100000.00"),
        ("tax", "Output CGST", "0.00", "14000.00"),
        ("tax", "Output SGST", "0.00", "14000.00"),
        ("tax", "Output Cess", "0.00", "12000.00")]
    assert p["lines"][-1]["will_create"] is True       # created on first use
    assert p["tax"]["cess"] == "12000.00"
    assert p["tax"]["invoice_total"] == "140000.00"
    [line] = p["gst"]["lines"]
    assert (line["cgst"], line["sgst"], line["cess"]) == (
        "14000.00", "14000.00", "12000.00")


def test_cess_rounds_half_up_per_line_and_enters_round_off():
    p = compose(parse_intent(_money(taxable_value="1000.05",
                                    cess_rate="12.5")),
                _facts({"party": CUSTOMER}))
    _balanced(p)
    # cess = 125.00625 → 125.01; exact 1000.05 + 140.01 + 140.01 + 125.01
    assert p["tax"]["cess"] == "125.01"
    assert p["tax"]["round_off"] == "-0.08"
    assert p["tax"]["invoice_total"] == "1405.00"


def test_purchase_cess_is_input_cess():
    p = compose(parse_intent(_money("purchase", SUPPLIER)),
                _facts({"party": SUPPLIER}))
    assert ("tax", "Input Cess", "12000.00", "0.00") in _rows(p)
    assert p["tax"]["invoice_total"] == "140000.00"


def test_rcm_cess_heads_and_supplier_owed_taxable():
    p = compose(parse_intent(_money("purchase", GTA)),
                _facts({"party": GTA}))
    _balanced(p)
    rows = _rows(p)
    assert ("tax", "Input Cess (RCM)", "12000.00", "0.00") in rows
    assert ("tax", "Output Cess (RCM)", "0.00", "12000.00") in rows
    assert rows[-1] == ("party", "GTA Movers", "0.00", "100000.00")


@pytest.mark.parametrize("bad,msg", [
    ("401", "cess_rate must be from 0 to 400"),
    ("-1", "cess_rate must be from 0 to 400"),
    ("abc", "cess_rate must be a decimal string"),
    ("1.00001", "cess_rate must have at most 4 decimal places")])
def test_bad_cess_rate(bad, msg):
    with pytest.raises(EntryError, match=msg):
        parse_intent(_money(cess_rate=bad))


def test_cess_rate_defaults_to_zero():
    raw = _money()
    raw.pop("cess_rate")
    p = compose(parse_intent(raw), _facts({"party": CUSTOMER}))
    assert p["tax"]["cess"] == "0.00"
    assert [x[1] for x in _rows(p) if x[0] == "tax"] == ["Output CGST",
                                                         "Output SGST"]


def _items_raw(lines, **kw):
    raw = {"type": "sales", "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(CUSTOMER.id), "place_of_supply": "auto",
           "items": lines}
    raw.update(kw)
    return raw


def _item_facts(**kw):
    return _facts({"party": CUSTOMER}, item_facts={CAR.id: CAR, TYRE.id: TYRE},
                  nominals={D("28"): SALES_28},
                  nominal_names={D("28"): "Sales GST 28%"}, **kw)


def test_items_use_their_own_cess_or_the_sent_one():
    p = compose(parse_intent(_items_raw([
        {"stock_item_id": str(CAR.id), "qty": "1", "rate": "100000"},
        {"stock_item_id": str(TYRE.id), "qty": "4", "rate": "2500"},
        {"stock_item_id": str(CAR.id), "qty": "1", "rate": "50000",
         "cess_rate": "15"}])), _item_facts())
    _balanced(p)
    assert [(x["name"], x["cess_rate"], x["cess"]) for x in p["items"]] == [
        ("Car", "12", "12000.00"), ("Tyre", "0", "0.00"),
        ("Car", "15", "7500.00")]
    assert p["tax"]["cess"] == "19500.00"
    by_hsn = {x["hsn_sac"]: x for x in p["gst"]["lines"]}
    assert by_hsn["8703"]["cess"] == "19500.00"
    assert by_hsn["4011"]["cess"] == "0.00"


def test_top_level_cess_rate_with_items_is_refused():
    with pytest.raises(EntryError) as e:
        parse_intent(_items_raw([{"stock_item_id": str(CAR.id), "qty": "1",
                                  "rate": "10"}], cess_rate="12"))
    assert str(e.value) == CESS_PER_ITEM
    with pytest.raises(EntryError, match=r"items\[0\]\.cess_rate must be "
                                         r"from 0 to 400"):
        parse_intent(_items_raw([{"stock_item_id": str(CAR.id), "qty": "1",
                                  "rate": "10", "cess_rate": "500"}]))


# --- notes (E-C3 limits) ----------------------------------------------------------
def _original(**kw):
    kw.setdefault("rates", {D("28"): nt.Amounts(
        D("100000"), D(0), D("14000"), D("14000"), D("12000"))})
    return nt.OriginalFacts(
        id=uuid.uuid4(), number="S0001", nature="sales",
        date=date(2026, 5, 2), invoice_no="S0001",
        invoice_date=date(2026, 5, 2), place_of_supply="27",
        split="cgst_sgst", party_ledger_id=CUSTOMER.id, **kw)


def test_item_note_uses_the_invoices_cess_rate():
    orig = _original(items={CAR.id: nt.OriginalItem(
        "Car", "NOS", D("1"), D("28"), cess_rate=D("12"))})
    car_now = ItemFact(CAR.id, "Car", "NOS", D("28"), "8703",
                       cess_rate=D("20"))                 # changed since
    raw = _items_raw([{"stock_item_id": str(CAR.id), "qty": "1",
                       "rate": "100000"}], type="credit_note",
                     note_reason="return",
                     against_voucher_id=str(orig.id))
    p = compose(parse_intent(raw), _facts(
        {"party": CUSTOMER}, item_facts={CAR.id: car_now},
        nominals={D("28"): SALES_28}, nominal_names={D("28"): "x"},
        original=orig))
    assert p["items"][0]["cess_rate"] == "12"
    assert ("tax", "Output Cess", "12000.00", "0.00") in _rows(p)


def test_note_cess_limit():
    orig = _original()
    over = nt.limit_violation("credit_note", orig, {D("28"): nt.Amounts(
        D("10000"), D(0), D("1400"), D("1400"), D("13000"))}, {})
    assert over == "Only ₹12,000.00 Cess at 28% is left to credit on S0001"
    assert nt.limit_violation("credit_note", orig, {D("28"): nt.Amounts(
        D("10000"), D(0), D("1400"), D("1400"), D("1200"))}, {}) is None
    bal = nt.balance(orig)
    assert bal["by_rate"][0]["cess"] == "12000.00"


def test_final_note_clamps_cess_to_what_is_left():
    orig = _original(
        rates={D("28"): nt.Amounts(D("100.03"), D(0), D("14.00"),
                                   D("14.00"), D("12.00"))})
    raw = _money("credit_note", taxable_value="100.03", note_reason="other",
                 against_voucher_id=str(orig.id))
    p = compose(parse_intent(raw), _facts({"party": CUSTOMER},
                                          original=orig))
    # computed cess 12.0036 → 12.00 equals what is left; taxes 14.00 each
    assert p["tax"]["cess"] == "12.00"
    rem = nt.Amounts(D("100"), D(0), D("14"), D("14"), D("11.99"))
    assert nt.clamp_final_tax(rem, D("100"), D("14"), D("14"), D(0),
                              D("12")) == (D("14"), D("14"), D(0),
                                           D("11.99"))


# --- derivation (E-C2) --------------------------------------------------------------
def test_tally_and_derive_cess():
    rows = [("Acme", None, D("140000"), D(0)),
            ("Sales GST 28%", None, D(0), D("100000")),
            ("Output CGST", "OUTPUT_CGST", D(0), D("14000")),
            ("Output SGST", "OUTPUT_SGST", D(0), D("14000")),
            ("Output Cess", "OUTPUT_CESS", D(0), D("12000"))]
    assert gd.tally_cess("sales", rows) == D("12000")
    assert gd.tally_cess("purchase", rows) == 0
    d = gd.derive_gst_lines(taxable_by_rate={D("28"): D("100000")},
                            cgst=D("14000"), sgst=D("14000"), igst=D(0),
                            cess=D("12000"))
    assert d.complete and d.lines[0].cess == D("12000.00")
    # two rates: the cess total cannot be placed → incomplete, never spread
    d = gd.derive_gst_lines(
        taxable_by_rate={D("28"): D("100000"), D("18"): D("1000")},
        cgst=D("14090"), sgst=D("14090"), igst=D(0), cess=D("12000"))
    assert not d.complete and d.lines == []


# --- stock master (E-C1) -------------------------------------------------------------
def test_parse_cess_rate_and_group_copy():
    assert sd.parse_cess_rate(None) is None and sd.parse_cess_rate("") is None
    assert sd.parse_cess_rate("12") == D("12.0000")
    assert sd.parse_cess_rate("400") == D("400.0000")

    class G:
        def __init__(self, id, parent_id, cess_rate, gst_rate=None):
            self.id, self.parent_id = id, parent_id
            self.hsn_sac, self.gst_rate, self.cess_rate = None, gst_rate, \
                cess_rate
    top = G(1, None, D("12"), D("28"))
    child = G(2, 1, None)
    assert sd.group_defaults([top, child], child) == {"gst_rate": "28",
                                                      "cess_rate": "12"}


# --- returns (E-C7) ---------------------------------------------------------------------
def _v(nature, number, lines, **kw):
    return gr.GstVoucher(id=uuid.uuid4(), nature=nature, number=number,
                         date=date(2026, 5, 10), status="posted",
                         lines=tuple(lines), **kw)


def _L(taxable, cgst, sgst, cess, rate=28, hsn="8703"):
    return gr.Line(gst_rate=D(rate), taxable=D(taxable), cgst=D(cgst),
                   sgst=D(sgst), cess=D(cess), hsn=hsn)


def test_returns_carry_cess_and_set_off_cess_only_against_cess():
    vs = [_v("sales", "S1", [_L(100000, 14000, 14000, 12000)],
             party_gstin="27CCCCC3333C1Z2", place_of_supply="27",
             invoice_value=D("140000")),
          _v("purchase", "P1", [_L(20000, 2800, 2800, 3000)],
             party_invoice_no="M1"),
          _v("purchase", "P2", [gr.Line(gst_rate=D(18), taxable=D(10000),
                                        igst=D(50000))],
             party_invoice_no="M2")]
    sel = gr.select(vs, gr.parse_period("2026-05"))
    b = gr.gstr3b(sel, company_state="27")
    assert b["3_1"]["a"]["cess"] == D("12000.00")
    assert b["4"]["a5"]["cess"] == D("3000.00")
    heads = {h["head"]: h for h in b["6_1"]["heads"]}
    # cess 12,000: 3,000 from cess credit, 9,000 cash — the large IGST credit
    # never pays cess
    assert heads["Cess"]["paid_by"]["cess"] == D("3000.00")
    assert heads["Cess"]["paid_by"]["igst"] == D("0.00")
    assert heads["Cess"]["cash"] == D("9000.00")
    g1 = gr.gstr1(sel, company_state="27")
    assert g1["sections"]["b2b"][0]["cess"] == D("12000.00")
    assert g1["sections"]["hsn_b2b"][0]["cess"] == D("12000.00")
    assert g1["sections"]["hsn_b2b"][0]["total_value"] == D("140000.00")
    reg = gr.register(sel, "input")
    assert reg["totals"]["cess"] == D("3000.00")
