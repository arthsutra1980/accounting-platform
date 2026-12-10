"""Plan 0018 B2 — credit / debit notes: the pure composer, the limits, the note
balance, the GST time-limit warning and the stock row signs. No DB."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.domain import gst_detail as gd
from app.domain import notes as nt
from app.domain import stock as sd
from app.domain.manual_entry import (EntryError, EntryFacts, ItemFact,
                                     LedgerFact, compose, default_narration,
                                     parse_intent)

FY = str(uuid.uuid4())
VT = uuid.uuid4()
CUSTOMER = LedgerFact(uuid.uuid4(), "Acme Traders", "customer", "29")
SUPPLIER = LedgerFact(uuid.uuid4(), "Steel Co", "supplier", "27",
                      gstin="27AAAAA0000A1Z5", registration_type="Regular")
SYSTEM = {code: LedgerFact(uuid.uuid4(), name, "tax") for code, name in (
    ("OUTPUT_CGST", "Output CGST"), ("OUTPUT_SGST", "Output SGST"),
    ("OUTPUT_IGST", "Output IGST"), ("INPUT_CGST", "Input CGST"),
    ("INPUT_SGST", "Input SGST"), ("INPUT_IGST", "Input IGST"))}
SYSTEM["ROUND_OFF"] = LedgerFact(uuid.uuid4(), "Round Off", "other")
ROD = ItemFact(uuid.uuid4(), "Rod", "KGS", D("18"), "7208")
BOLT = ItemFact(uuid.uuid4(), "Bolt", "NOS", D("5"), "7318")
AGAINST = str(uuid.uuid4())


def _original(nature="sales", *, split="igst", rates=None, items=None,
              used_rates=None, used_qty=None, inv_date=date(2026, 4, 10),
              number="S0004"):
    return nt.OriginalFacts(
        id=uuid.UUID(AGAINST), number=number, nature=nature, date=inv_date,
        invoice_no=number, invoice_date=inv_date, place_of_supply="29",
        split=split, party_ledger_id=CUSTOMER.id,
        rates=rates if rates is not None else {
            D("18"): nt.Amounts(D("10000.00"), D("1800.00"))},
        items=items or {}, used_rates=used_rates or {},
        used_qty=used_qty or {})


def _facts(party, *, original=None, company_state="27", name="Credit Note",
           nominal_name="Sales GST 18%", **kw):
    return EntryFacts(fy_start=date(2026, 4, 1), fy_end=date(2027, 3, 31),
                      fy_label="2026-27", company_state_code=company_state,
                      voucher_type_id=VT, voucher_type_name=name,
                      slots={"party": party}, system=SYSTEM,
                      nominal_name=nominal_name, original=original, **kw)


def _cn(**kw):
    raw = {"type": "credit_note", "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(CUSTOMER.id), "taxable_value": "2000.00",
           "gst_rate": "18", "note_reason": "price_change",
           "against_voucher_id": AGAINST}
    raw.update(kw)
    return raw


def _dn(**kw):
    raw = {"type": "debit_note", "fy_id": FY, "date": "2026-05-02",
           "party_ledger_id": str(SUPPLIER.id), "taxable_value": "2000.00",
           "gst_rate": "18", "note_reason": "return",
           "against_voucher_id": AGAINST}
    raw.update(kw)
    return raw


def _rows(p):
    return [(x["role"], x["ledger_name"], x["debit"], x["credit"])
            for x in p["lines"]]


# --- parse -------------------------------------------------------------------
def test_parse_requires_reason_and_original_identity():
    with pytest.raises(EntryError, match="note_reason is required"):
        parse_intent(_cn(note_reason=None))
    with pytest.raises(EntryError, match="note_reason must be one of"):
        parse_intent(_cn(note_reason="oops"))
    # no against_voucher_id → the typed original is required
    with pytest.raises(EntryError, match="original_invoice_no is required"):
        parse_intent(_cn(against_voucher_id=None))
    with pytest.raises(EntryError, match="original_invoice_date is required"):
        parse_intent(_cn(against_voucher_id=None, original_invoice_no="X1"))
    i = parse_intent(_cn(against_voucher_id=None, original_invoice_no=" X1 ",
                         original_invoice_date="2026-04-01"))
    assert (i.original_invoice_no, i.original_invoice_date) == (
        "X1", date(2026, 4, 1))
    # ignored when the original is linked
    i = parse_intent(_cn(original_invoice_no="X1",
                         original_invoice_date="2026-04-01"))
    assert i.original_invoice_no is None and i.original_invoice_date is None
    assert i.against_voucher_id == uuid.UUID(AGAINST)


def test_parse_typed_original_date_not_after_entry_and_length():
    with pytest.raises(EntryError, match="before the original invoice date"):
        parse_intent(_cn(against_voucher_id=None, original_invoice_no="X1",
                         original_invoice_date="2026-06-01"))
    with pytest.raises(EntryError, match="at most 32"):
        parse_intent(_cn(against_voucher_id=None, original_invoice_no="X" * 33,
                         original_invoice_date="2026-04-01"))


def test_items_only_for_a_return():
    items = [{"stock_item_id": str(ROD.id), "qty": "1", "rate": "100"}]
    with pytest.raises(EntryError, match="only for a note with note_reason"):
        parse_intent({**_cn(), "taxable_value": None, "gst_rate": None,
                      "items": items})
    with pytest.raises(EntryError, match="either items or taxable"):
        parse_intent({**_cn(note_reason="return"), "items": items})
    i = parse_intent({**_cn(note_reason="return"), "taxable_value": None,
                      "gst_rate": None, "items": items})
    assert i.has_items and i.is_note and not i.is_invoice


def test_debit_note_keeps_suppliers_credit_note_no():
    i = parse_intent(_dn(party_invoice_no="CN/77",
                         party_invoice_date="2026-05-01"))
    assert (i.party_invoice_no, i.party_invoice_date) == ("CN/77",
                                                          date(2026, 5, 1))
    # a credit note has no such fields; sales-only external no. ignored too
    i = parse_intent(_cn(party_invoice_no="CN/77", external_invoice_no="Z"))
    assert i.party_invoice_no is None and i.external_invoice_no is None


# --- compose: money-only, both directions ------------------------------------
def test_credit_note_inter_posts_dr_sales_dr_output_igst_cr_party():
    p = compose(parse_intent(_cn()), _facts(CUSTOMER, original=_original()))
    assert _rows(p) == [
        ("nominal", "Sales GST 18%", "2000.00", "0.00"),
        ("tax", "Output IGST", "360.00", "0.00"),
        ("party", "Acme Traders", "0.00", "2360.00")]
    assert p["balanced"] and p["tax"]["split"] == "igst"
    assert p["voucher_type_name"] == "Credit Note"
    assert p["gst"]["lines"][0]["taxable_value"] == "2000.00"
    assert p["gst"]["lines"][0]["igst"] == "360.00"      # positive amounts
    assert p["gst"]["place_of_supply"] == "29"            # from the original


def test_debit_note_intra_posts_dr_party_cr_purchase_cr_input_heads():
    orig = _original("purchase", split="cgst_sgst", rates={
        D("18"): nt.Amounts(D("10000.00"), D(0), D("900.00"), D("900.00"))})
    p = compose(parse_intent(_dn()), _facts(
        SUPPLIER, original=orig, name="Debit Note",
        nominal_name="Purchase GST 18%"))
    assert _rows(p) == [
        ("party", "Steel Co", "2360.00", "0.00"),
        ("nominal", "Purchase GST 18%", "0.00", "2000.00"),
        ("tax", "Input CGST", "0.00", "180.00"),
        ("tax", "Input SGST", "0.00", "180.00")]
    assert p["balanced"] and p["tax"]["split"] == "cgst_sgst"


def test_split_comes_from_the_original_not_the_entry_choice():
    # the company (27) and the customer (29) differ → a fresh sale would be
    # IGST, but the original was CGST+SGST: the note follows the original
    orig = _original(split="cgst_sgst", rates={
        D("18"): nt.Amounts(D("10000.00"), D(0), D("900.00"), D("900.00"))})
    p = compose(parse_intent(_cn(place_of_supply="inter")),
                _facts(CUSTOMER, original=orig))
    assert p["tax"]["split"] == "cgst_sgst"
    assert [x["ledger_name"] for x in p["lines"] if x["role"] == "tax"] == [
        "Output CGST", "Output SGST"]


def test_note_without_original_uses_place_of_supply_like_an_invoice():
    typed = _cn(against_voucher_id=None, original_invoice_no="EXT-1",
                original_invoice_date="2026-04-01")
    p = compose(parse_intent(typed), _facts(CUSTOMER))    # 27 vs 29 → inter
    assert p["tax"]["split"] == "igst" and p["gst"]["place_of_supply"] == "29"
    p = compose(parse_intent({**typed, "place_of_supply": "intra"}),
                _facts(CUSTOMER))
    assert p["tax"]["split"] == "cgst_sgst"


def test_rounding_and_round_off_sides_mirror_the_invoice():
    # 999.99 @ 18 intra: tax 90.00 + 90.00, exact 1179.99 → 1180.00, +0.01
    orig = _original(split="cgst_sgst", rates={
        D("18"): nt.Amounts(D("999.99"), D(0), D("90.00"), D("90.00"))})
    p = compose(parse_intent(_cn(taxable_value="999.99")),
                _facts(CUSTOMER, original=orig))
    # credit note: party credited the whole-rupee total, round-off is a debit
    assert _rows(p) == [
        ("nominal", "Sales GST 18%", "999.99", "0.00"),
        ("tax", "Output CGST", "90.00", "0.00"),
        ("tax", "Output SGST", "90.00", "0.00"),
        ("round_off", "Round Off", "0.01", "0.00"),
        ("party", "Acme Traders", "0.00", "1180.00")]
    assert p["balanced"]
    orig = _original("purchase", split="cgst_sgst", rates={
        D("18"): nt.Amounts(D("999.99"), D(0), D("90.00"), D("90.00"))})
    p = compose(parse_intent(_dn(taxable_value="999.99")),
                _facts(SUPPLIER, original=orig,
                       nominal_name="Purchase GST 18%"))
    assert _rows(p) == [
        ("party", "Steel Co", "1180.00", "0.00"),
        ("nominal", "Purchase GST 18%", "0.00", "999.99"),
        ("tax", "Input CGST", "0.00", "90.00"),
        ("tax", "Input SGST", "0.00", "90.00"),
        ("round_off", "Round Off", "0.00", "0.01")]
    assert p["balanced"]


def test_date_before_the_original_invoice_is_422():
    with pytest.raises(EntryError, match="before the original invoice date"):
        compose(parse_intent(_cn(date="2026-04-09")),
                _facts(CUSTOMER, original=_original()))
    compose(parse_intent(_cn(date="2026-04-10")),             # same day: fine
            _facts(CUSTOMER, original=_original()))
    # typed original: same rule
    typed = _cn(against_voucher_id=None, original_invoice_no="E",
                original_invoice_date="2026-05-02", date="2026-05-02")
    compose(parse_intent(typed), _facts(CUSTOMER))


def test_final_note_never_claims_more_tax_than_is_left():
    # 100.20 @ 5 inter: IGST q(5.010) = 5.01; two notes of 50.10 each compute
    # q(2.505) = 2.51 → 5.02 > 5.01 without the clamp
    five = lambda t, i: {D("5"): nt.Amounts(D(t), D(i))}    # noqa: E731
    first = parse_intent(_cn(taxable_value="50.10", gst_rate="5"))
    orig = _original(rates=five("100.20", "5.01"))
    assert compose(first, _facts(CUSTOMER, original=orig))["tax"]["igst"] == \
        "2.51"
    orig2 = _original(rates=five("100.20", "5.01"),
                      used_rates=five("50.10", "2.51"))
    p2 = compose(first, _facts(CUSTOMER, original=orig2))
    assert p2["tax"]["igst"] == "2.50"            # clamped to what is left
    assert p2["balanced"]
    # not the last of the taxable → no clamp (the limit check decides)
    orig3 = _original(rates=five("200.40", "10.02"),
                      used_rates=five("100.20", "5.01"))
    assert compose(first, _facts(CUSTOMER, original=orig3))["tax"][
        "igst"] == "2.51"


# --- compose: with items -----------------------------------------------------
def _items(*rows):
    return [{"stock_item_id": str(i.id), "qty": q, "rate": r,
             **({"gst_rate": g} if g else {})} for i, q, r, g in rows]


def test_credit_note_with_items_uses_the_originals_rate_and_item_lines():
    orig = _original(
        rates={D("18"): nt.Amounts(D("5000.00"), D("900.00"))},
        items={ROD.id: nt.OriginalItem("Rod", "KGS", D("50"), D("18"))})
    # the item's own rate is now 12, but the invoice used 18: the note follows
    rod_now = ItemFact(ROD.id, "Rod", "KGS", D("12"), "7208")
    intent = parse_intent({**_cn(note_reason="return"), "taxable_value": None,
                           "gst_rate": None,
                           "items": _items((ROD, "10", "100", None))})
    facts = _facts(CUSTOMER, original=orig,
                   item_facts={ROD.id: rod_now},
                   nominals={D("18"): None},
                   nominal_names={D("18"): "Sales GST 18%"})
    p = compose(intent, facts)
    assert _rows(p) == [
        ("nominal", "Sales GST 18%", "1000.00", "0.00"),
        ("tax", "Output IGST", "180.00", "0.00"),
        ("party", "Acme Traders", "0.00", "1180.00")]
    assert p["items"][0]["qty"] == "10.000" and p["items"][0]["gst_rate"] == "18"
    g = p["gst"]["lines"][0]
    assert (g["hsn_sac"], g["qty"], g["uqc"], g["taxable_value"]) == (
        "7208", "10.000", "KGS", "1000.00")


def test_debit_note_with_two_rates_has_a_nominal_per_rate():
    orig = _original("purchase", split="cgst_sgst", rates={
        D("5"): nt.Amounts(D("1000.00"), D(0), D("25.00"), D("25.00")),
        D("18"): nt.Amounts(D("2000.00"), D(0), D("180.00"), D("180.00"))},
        items={ROD.id: nt.OriginalItem("Rod", "KGS", D("20"), D("18")),
               BOLT.id: nt.OriginalItem("Bolt", "NOS", D("10"), D("5"))})
    intent = parse_intent({**_dn(), "taxable_value": None, "gst_rate": None,
                           "items": _items((ROD, "5", "100", None),
                                           (BOLT, "4", "50", None))})
    facts = _facts(SUPPLIER, original=orig, name="Debit Note",
                   item_facts={ROD.id: ROD, BOLT.id: BOLT},
                   nominals={D("5"): None, D("18"): None},
                   nominal_names={D("5"): "Purchase GST 5%",
                                  D("18"): "Purchase GST 18%"})
    p = compose(intent, facts)
    # Rod 5 × 100 @ 18 → 500 + 45 + 45; Bolt 4 × 50 @ 5 → 200 + 5 + 5
    assert p["balanced"]
    assert _rows(p) == [
        ("party", "Steel Co", "800.00", "0.00"),
        ("nominal", "Purchase GST 5%", "0.00", "200.00"),
        ("nominal", "Purchase GST 18%", "0.00", "500.00"),
        ("tax", "Input CGST", "0.00", "50.00"),
        ("tax", "Input SGST", "0.00", "50.00")]
    assert [(g["gst_rate"], g["taxable_value"], g["cgst"])
            for g in p["gst"]["lines"]] == [
        ("5", "200.00", "5.00"), ("18", "500.00", "45.00")]


# --- limits (B-C4) -----------------------------------------------------------
def _new(taxable, igst="0", cgst="0", sgst="0", rate="18"):
    return {D(rate): nt.Amounts(D(taxable), D(igst), D(cgst), D(sgst))}


def test_limit_per_rate_taxable_and_head_messages():
    orig = _original(used_rates={D("18"): nt.Amounts(D("7000.00"),
                                                     D("1260.00"))})
    assert nt.limit_violation("credit_note", orig, _new("3000.00", "540.00"),
                              {}) is None
    msg = nt.limit_violation("credit_note", orig, _new("3000.01", "540.00"), {})
    assert msg == "Only ₹3,000.00 taxable at 18% is left to credit on S0004"
    msg = nt.limit_violation("credit_note", orig, _new("100.00", "600.00"), {})
    assert msg == "Only ₹540.00 IGST at 18% is left to credit on S0004"
    # CGST on an IGST original: nothing of that head is left
    msg = nt.limit_violation("credit_note", orig,
                             _new("100.00", cgst="9.00", sgst="9.00"), {})
    assert msg == "Only ₹0.00 CGST at 18% is left to credit on S0004"
    # a rate the original never had
    msg = nt.limit_violation("credit_note", orig, _new("10.00", rate="5"), {})
    assert msg == "5% is not a GST rate on S0004"
    # a debit note says "debit"
    msg = nt.limit_violation("debit_note", orig, _new("4000.00"), {})
    assert msg == "Only ₹3,000.00 taxable at 18% is left to debit on S0004"


def test_limit_per_item_qty():
    orig = _original(
        items={ROD.id: nt.OriginalItem("Rod", "KGS", D("10"), D("18"))},
        used_qty={ROD.id: D("7")})
    assert nt.limit_violation("credit_note", orig, {}, {ROD.id: D("3")}) is None
    msg = nt.limit_violation("credit_note", orig, {}, {ROD.id: D("3.001")})
    assert msg == "Only 3 KGS of Rod is left to return on S0004"
    msg = nt.limit_violation("credit_note", orig, {}, {BOLT.id: D("1")},
                             {BOLT.id: "Bolt"})
    assert msg == "Bolt is not on S0004"


def test_note_balance_lists_what_is_left():
    orig = _original(
        rates={D("5"): nt.Amounts(D("1000.00"), D("50.00")),
               D("18"): nt.Amounts(D("2000.00"), D("360.00"))},
        items={ROD.id: nt.OriginalItem("Rod", "KGS", D("10"), D("18")),
               BOLT.id: nt.OriginalItem("Bolt", "NOS", D("4"), D("5"))},
        used_rates={D("5"): nt.Amounts(D("1000.00"), D("50.00")),
                    D("18"): nt.Amounts(D("500.00"), D("90.00"))},
        used_qty={BOLT.id: D("4"), ROD.id: D("2.5")})
    assert nt.balance(orig) == {
        "by_rate": [{"gst_rate": "18", "taxable": "1500.00",
                     "igst": "270.00", "cgst": "0.00", "sgst": "0.00",
                     "cess": "0.00"}],
        "items": [{"stock_item_id": str(ROD.id), "name": "Rod",
                   "qty": "7.500"}]}


def test_split_of_original():
    from app.domain.gst_detail import GstLine
    ig = [GstLine(1, None, D(18), D(100), D(18), D(0), D(0))]
    cs = [GstLine(1, None, D(18), D(100), D(0), D(9), D(9))]
    nil = [GstLine(1, None, D(0), D(100), D(0), D(0), D(0))]
    assert nt.split_of(ig, "29", "27") == "igst"
    assert nt.split_of(cs, "27", "27") == "cgst_sgst"
    assert nt.split_of(nil, "29", "27") == "igst"       # no tax: by the place
    assert nt.split_of(nil, "27", "27") == "cgst_sgst"
    assert nt.split_of(nil, None, "27") == "cgst_sgst"


def test_time_limit_is_30_november_after_the_invoices_fy():
    assert nt.time_limit_deadline(date(2026, 4, 1)) == date(2027, 11, 30)
    assert nt.time_limit_deadline(date(2027, 3, 31)) == date(2027, 11, 30)
    assert nt.time_limit_warning(date(2026, 4, 10),
                                 date(2027, 11, 30)) is None
    assert nt.time_limit_warning(date(2026, 4, 10), date(2027, 12, 1)) == (
        "Past the GST time limit for notes on this invoice "
        "(30 Nov after its financial year)")
    p = compose(parse_intent(_cn(date="2027-03-01")),
                _facts(CUSTOMER, original=_original(inv_date=date(2026, 4, 10))))
    assert p["gst_warnings"] == []


def test_inr_grouping():
    assert nt.inr(D("3000")) == "3,000.00"
    assert nt.inr(D("999.5")) == "999.50"
    assert nt.inr(D("1234567.5")) == "12,34,567.50"
    assert nt.inr(D("0")) == "0.00"


# --- GST detail helpers ---------------------------------------------------------
def test_invoice_no_of_notes():
    assert gd.invoice_no("credit_note", "ignored", "x", "CN0001") == "CN0001"
    assert gd.invoice_no("debit_note", "SUP/CN/9", None, "DN0001") == "SUP/CN/9"
    assert gd.invoice_no("debit_note", None, None, "DN0001") == "DN0001"
    assert gd.invoice_no("debit_note", None, None, None) is None


def test_tally_lines_of_a_posted_note():
    rows_cn = [("Acme", None, D(0), D("2360.00")),
               ("Sales GST 18%", None, D("2000.00"), D(0)),
               ("Output IGST", "OUTPUT_IGST", D("360.00"), D(0))]
    assert gd.tally_ledger_lines("credit_note", rows_cn) == (
        {D(18): D("2000.00")}, D(0), D(0), D("360.00"))
    rows_dn = [("Steel", None, D("2360.00"), D(0)),
               ("Purchase GST 18%", None, D(0), D("2000.00")),
               ("Input CGST", "INPUT_CGST", D(0), D("180.00")),
               ("Input SGST", "INPUT_SGST", D(0), D("180.00"))]
    assert gd.tally_ledger_lines("debit_note", rows_dn) == (
        {D(18): D("2000.00")}, D("180.00"), D("180.00"), D(0))
    # a credit note never reads purchase nominals / input heads
    assert gd.tally_ledger_lines("credit_note", rows_dn) == ({}, D(0), D(0),
                                                             D(0))


def test_place_of_supply_of_a_note_follows_its_side():
    assert gd.place_of_supply("credit_note", "27", "29") == "29"
    assert gd.place_of_supply("debit_note", "27", "29") == "27"


# --- stock rows --------------------------------------------------------------
def test_stock_kinds_and_signs_of_returns():
    assert sd.kind_for_voucher_nature("credit_note") == "sales_return"
    assert sd.kind_for_voucher_nature("debit_note") == "purchase_return"
    assert sd.signed("sales_return", D("2"), D("200"), False) == (D("2"),
                                                                  D("200"))
    assert sd.signed("purchase_return", D("2"), D("200"), False) == (
        D("-2"), D("-200"))
    assert sd.signed("purchase_return", D("2"), D("200"), True) == (
        D("2"), D("200"))
    assert sd.signed("sales", D("2"), D("200"), False) == (D("-2"), D("-200"))
    assert sd.signed("purchase", D("2"), D("200"), False) == (D("2"), D("200"))


def test_returns_move_weighted_average_valuation():
    # bought 10 for 1000, sold 4: closing 6 → 600 (avg 100)
    base = sd.valuation(pur_qty=D(10), pur_value=D(1000), sold_qty=D(4))
    assert (base.close_qty, base.close_value) == (D(6), D("600.00"))
    # a sales return of 1: sold 3 → closing 7, still at avg 100 → 700
    v = sd.valuation(pur_qty=D(10), pur_value=D(1000), sold_qty=D(3))
    assert (v.close_qty, v.close_value) == (D(7), D("700.00"))
    # a purchase return of 3 @ 100: purchases 7 for 700, sold 4 → 3 → 300
    v = sd.valuation(pur_qty=D(7), pur_value=D(700), sold_qty=D(4))
    assert (v.close_qty, v.close_value, v.avg_cost) == (D(3), D("300.00"),
                                                        D("100.0000"))


def test_default_narration_of_a_note():
    i = parse_intent(_cn())
    p = compose(i, _facts(CUSTOMER, original=_original()))
    assert default_narration(i, p) == "Credit note – Acme Traders"
