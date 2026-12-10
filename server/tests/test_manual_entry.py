"""Plan 0009 BE5 — the pure manual-entry composer (contract C4 + C6). No DB."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain import coa
from app.domain.manual_entry import (EntryError, EntryFacts, LedgerFact,
                                     compose, default_narration, parse_intent)

FY = str(uuid.uuid4())
VT = uuid.uuid4()
CUSTOMER = LedgerFact(uuid.uuid4(), "Acme Traders", "customer", "29")
SUPPLIER = LedgerFact(uuid.uuid4(), "Steel Co", "supplier", "27")
BANK = LedgerFact(uuid.uuid4(), "HDFC", "bank")
CASH = LedgerFact(uuid.uuid4(), "Cash", "cash")
RENT = LedgerFact(uuid.uuid4(), "Rent", "expense")
SYSTEM = {code: LedgerFact(uuid.uuid4(), name, "tax") for code, name in (
    ("OUTPUT_CGST", "Output CGST"), ("OUTPUT_SGST", "Output SGST"),
    ("OUTPUT_IGST", "Output IGST"), ("INPUT_CGST", "Input CGST"),
    ("INPUT_SGST", "Input SGST"), ("INPUT_IGST", "Input IGST"))}
SYSTEM["ROUND_OFF"] = LedgerFact(uuid.uuid4(), "Round Off", "other")


def _facts(slots, company_state="27", nominal=None, nominal_name="Sales GST 18%"):
    return EntryFacts(fy_start=date(2026, 4, 1), fy_end=date(2027, 3, 31),
                      fy_label="2026-27", company_state_code=company_state,
                      voucher_type_id=VT, voucher_type_name="Sales",
                      slots=slots, system=SYSTEM, nominal=nominal,
                      nominal_name=nominal_name)


def _sales(**kw):
    raw = {"type": "sales", "fy_id": FY, "date": "2026-04-30",
           "party_ledger_id": str(CUSTOMER.id), "taxable_value": "10000.00",
           "gst_rate": "18", "place_of_supply": "auto"}
    raw.update(kw)
    return raw


def _purchase(**kw):
    raw = {"type": "purchase", "fy_id": FY, "date": "2026-04-30",
           "party_ledger_id": str(SUPPLIER.id), "taxable_value": "999.99",
           "gst_rate": "18", "place_of_supply": "intra"}
    raw.update(kw)
    return raw


def _rows(p):
    return [(x["role"], x["ledger_name"], x["debit"], x["credit"]) for x in p["lines"]]


def _balanced(p):
    assert p["total_debit"] == p["total_credit"] and p["balanced"] is True
    dr = sum(Decimal(x["debit"]) for x in p["lines"])
    cr = sum(Decimal(x["credit"]) for x in p["lines"])
    assert dr == cr == Decimal(p["total_debit"])
    for x in p["lines"]:                    # never a 0/0 line, never both sides
        assert (Decimal(x["debit"]) == 0) != (Decimal(x["credit"]) == 0)


# --- C6 fixtures ------------------------------------------------------------
def test_fixture_sales_inter_igst():
    p = compose(parse_intent(_sales()), _facts({"party": CUSTOMER}))
    _balanced(p)
    assert _rows(p) == [
        ("party", "Acme Traders", "11800.00", "0.00"),
        ("nominal", "Sales GST 18%", "0.00", "10000.00"),
        ("tax", "Output IGST", "0.00", "1800.00")]
    assert p["tax"] == {"split": "igst", "cgst": "0.00", "sgst": "0.00",
                        "igst": "1800.00", "round_off": "0.00",
                        "invoice_total": "11800.00",
                        "reverse_charge": False, "cess": "0.00"}
    assert p["lines"][1]["will_create"] is True and p["lines"][1]["ledger_id"] is None
    assert p["lines"][0]["will_create"] is False


def test_fixture_purchase_intra_round_off():
    p = compose(parse_intent(_purchase()),
                _facts({"party": SUPPLIER}, nominal_name="Purchase GST 18%"))
    _balanced(p)
    assert _rows(p) == [
        ("nominal", "Purchase GST 18%", "999.99", "0.00"),
        ("tax", "Input CGST", "90.00", "0.00"),
        ("tax", "Input SGST", "90.00", "0.00"),
        ("round_off", "Round Off", "0.01", "0.00"),
        ("party", "Steel Co", "0.00", "1180.00")]
    assert p["tax"]["round_off"] == "0.01"
    assert p["tax"]["invoice_total"] == "1180.00"
    assert p["tax"]["split"] == "cgst_sgst"


def test_fixture_sales_exempt():
    nominal = LedgerFact(uuid.uuid4(), "Sales exempted", "income")
    intent = parse_intent(_sales(taxable_value="1000.00", gst_rate="0"))
    assert intent.nominal_spec().name == "Sales exempted"
    p = compose(intent, _facts({"party": CUSTOMER}, nominal=nominal))
    _balanced(p)
    assert _rows(p) == [("party", "Acme Traders", "1000.00", "0.00"),
                        ("nominal", "Sales exempted", "0.00", "1000.00")]
    assert p["lines"][1]["will_create"] is False
    assert p["tax"]["invoice_total"] == "1000.00"


def test_negative_round_off_sales_is_debit():
    # 1000.50 @ 0% → exact 1000.50 → total 1001.00 (HALF_UP) → +0.50 Cr.
    p = compose(parse_intent(_sales(taxable_value="1000.50", gst_rate="0")),
                _facts({"party": CUSTOMER}))
    assert _rows(p)[-1] == ("round_off", "Round Off", "0.00", "0.50")
    # 1000.40 @ 0% → total 1000.00 → round_off −0.40 → Dr 0.40 on a sale
    p = compose(parse_intent(_sales(taxable_value="1000.40", gst_rate="0")),
                _facts({"party": CUSTOMER}))
    _balanced(p)
    assert p["tax"]["round_off"] == "-0.40"
    assert _rows(p)[-1] == ("round_off", "Round Off", "0.40", "0.00")
    assert _rows(p)[0] == ("party", "Acme Traders", "1000.00", "0.00")


def test_negative_round_off_purchase_is_credit():
    p = compose(parse_intent(_purchase(taxable_value="1000.40", gst_rate="0")),
                _facts({"party": SUPPLIER}))
    _balanced(p)
    assert _rows(p) == [("nominal", "Sales GST 18%", "1000.40", "0.00"),
                        ("round_off", "Round Off", "0.00", "0.40"),
                        ("party", "Steel Co", "0.00", "1000.00")]


def test_auto_intra_when_states_match_and_quarter_rate():
    p = compose(parse_intent(_sales(gst_rate="0.25")),
                _facts({"party": CUSTOMER}, company_state="29"))
    _balanced(p)
    assert p["tax"]["split"] == "cgst_sgst"
    assert p["tax"]["cgst"] == p["tax"]["sgst"] == "12.50"


def test_receipt_and_payment_line_order():
    r = parse_intent({"type": "receipt", "fy_id": FY, "date": "2026-05-01",
                      "party_ledger_id": str(CUSTOMER.id), "amount": "500.00",
                      "cash_bank_ledger_id": str(BANK.id),
                      "taxable_value": "ignored"})
    p = compose(r, _facts({"party": CUSTOMER, "cash_bank": BANK}))
    _balanced(p)
    assert p["tax"] is None
    assert _rows(p) == [("cash_bank", "HDFC", "500.00", "0.00"),
                        ("party", "Acme Traders", "0.00", "500.00")]
    assert default_narration(r, p) == "Receipt – Acme Traders"

    pay = parse_intent({"type": "payment", "fy_id": FY, "date": "2026-05-01",
                        "pay_to": "party", "party_ledger_id": str(SUPPLIER.id),
                        "amount": "250", "cash_bank_ledger_id": str(CASH.id)})
    p = compose(pay, _facts({"party": SUPPLIER, "cash_bank": CASH}))
    _balanced(p)
    assert _rows(p) == [("party", "Steel Co", "250.00", "0.00"),
                        ("cash_bank", "Cash", "0.00", "250.00")]

    exp = parse_intent({"type": "payment", "fy_id": FY, "date": "2026-05-01",
                        "pay_to": "expense", "expense_ledger_id": str(RENT.id),
                        "amount": "1200.00", "cash_bank_ledger_id": str(CASH.id)})
    p = compose(exp, _facts({"expense": RENT, "cash_bank": CASH}))
    _balanced(p)
    assert _rows(p) == [("expense", "Rent", "1200.00", "0.00"),
                        ("cash_bank", "Cash", "0.00", "1200.00")]
    assert default_narration(exp, p) == "Payment – Rent"


# --- 422 rules --------------------------------------------------------------
@pytest.mark.parametrize("raw,field", [
    ({"type": "journal"}, "type"),
    (_sales(fy_id=None), "fy_id"),
    (_sales(date=None), "date"),
    (_sales(date="30-04-2026"), "date"),
    (_sales(party_ledger_id=None), "party_ledger_id"),
    (_sales(party_ledger_id="nope"), "party_ledger_id"),
    (_sales(taxable_value=None), "taxable_value"),
    (_sales(taxable_value="0"), "taxable_value"),
    (_sales(taxable_value="-5.00"), "taxable_value"),
    (_sales(taxable_value="10.005"), "taxable_value"),
    (_sales(taxable_value="abc"), "taxable_value"),
    (_sales(taxable_value=10.5), "taxable_value"),
    (_sales(gst_rate="7"), "gst_rate"),
    (_sales(gst_rate=None), "gst_rate"),
    (_sales(place_of_supply="abroad"), "place_of_supply"),
    ({"type": "receipt", "fy_id": FY, "date": "2026-05-01",
      "cash_bank_ledger_id": str(BANK.id), "party_ledger_id": str(CUSTOMER.id)},
     "amount"),
    ({"type": "receipt", "fy_id": FY, "date": "2026-05-01", "amount": "1",
      "party_ledger_id": str(CUSTOMER.id)}, "cash_bank_ledger_id"),
    ({"type": "payment", "fy_id": FY, "date": "2026-05-01", "amount": "1",
      "cash_bank_ledger_id": str(CASH.id)}, "pay_to"),
    ({"type": "payment", "fy_id": FY, "date": "2026-05-01", "amount": "1",
      "cash_bank_ledger_id": str(CASH.id), "pay_to": "expense"},
     "expense_ledger_id"),
])
def test_parse_422(raw, field):
    with pytest.raises(EntryError, match=field):
        parse_intent(raw)


@pytest.mark.parametrize("raw,slots,field", [
    (_sales(party_ledger_id=str(SUPPLIER.id)), {"party": SUPPLIER},
     "party_ledger_id"),
    (_purchase(party_ledger_id=str(CUSTOMER.id)), {"party": CUSTOMER},
     "party_ledger_id"),
    ({"type": "receipt", "fy_id": FY, "date": "2026-05-01", "amount": "1",
      "party_ledger_id": str(CUSTOMER.id), "cash_bank_ledger_id": str(RENT.id)},
     {"party": CUSTOMER, "cash_bank": RENT}, "cash_bank_ledger_id"),
    ({"type": "payment", "fy_id": FY, "date": "2026-05-01", "amount": "1",
      "pay_to": "expense", "expense_ledger_id": str(BANK.id),
      "cash_bank_ledger_id": str(CASH.id)},
     {"expense": BANK, "cash_bank": CASH}, "expense_ledger_id"),
    (_sales(date="2027-04-01"), {"party": CUSTOMER}, "date"),
])
def test_compose_422(raw, slots, field):
    with pytest.raises(EntryError, match=field):
        compose(parse_intent(raw), _facts(slots))


def test_invoice_total_rounding_to_zero_is_refused():
    with pytest.raises(EntryError, match="taxable_value"):
        compose(parse_intent(_sales(taxable_value="0.49", gst_rate="0")),
                _facts({"party": CUSTOMER}))


def test_auto_with_blank_state_asks_for_intra_or_inter():
    blank = LedgerFact(uuid.uuid4(), "No-state Co", "customer", "")
    with pytest.raises(EntryError, match="place_of_supply.*intra"):
        compose(parse_intent(_sales(party_ledger_id=str(blank.id))),
                _facts({"party": blank}))
    with pytest.raises(EntryError, match="place_of_supply"):
        compose(parse_intent(_sales()), _facts({"party": CUSTOMER},
                                               company_state=""))
    # an explicit choice works without state codes
    p = compose(parse_intent(_sales(party_ledger_id=str(blank.id),
                                    place_of_supply="inter")),
                _facts({"party": blank}, company_state=""))
    assert p["tax"]["split"] == "igst"


@pytest.mark.parametrize("rate", ["0", "0.25", "3", "5", "12", "18", "28", "40"])
@pytest.mark.parametrize("taxable", ["0.50", "1.49", "999.99", "123456.78"])
@pytest.mark.parametrize("pos", ["intra", "inter"])
@pytest.mark.parametrize("etype", ["sales", "purchase"])
def test_always_balanced(rate, taxable, pos, etype):
    raw = (_sales if etype == "sales" else _purchase)(
        taxable_value=taxable, gst_rate=rate, place_of_supply=pos)
    party = CUSTOMER if etype == "sales" else SUPPLIER
    _balanced(compose(parse_intent(raw), _facts({"party": party})))


def test_nominal_names_match_coa():
    assert parse_intent(_purchase(gst_rate="0.25")).nominal_spec() == \
        coa.purchase_nominal(0.25)
    assert parse_intent(_sales(gst_rate="18.00")).nominal_spec().name == \
        "Sales GST 18%"
