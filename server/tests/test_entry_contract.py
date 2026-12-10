"""Plan 0009 BE7 — contract lock for the New entry API (contract_version 1).

Hard-codes the frozen C1–C5 key sets / enums and the C6 worked fixtures from
``memory/plans/0009-new-entry.md``. The frontend's TypeScript types are copied
field-for-field from the same contract, so ANY drift here is a contract change:
do not "fix" this test — follow the plan's contract-change procedure instead.
"""
from __future__ import annotations

import uuid
from datetime import date

from app.api.schemas import EntryIntentIn, LedgerCreateIn
from app.domain import ledger_kind, manual_entry
from app.domain.manual_entry import (EntryFacts, LedgerFact, compose,
                                     parse_intent)

from test_accounting_api import _create_fy, _org_company

CONTRACT_VERSION = 2   # v2 = plan 0010 K11 (kinds) + K9 (balance_checks)

# --- C1 / C2 / C3 / C4 / C5 key sets -----------------------------------------
C1_LEDGER_KEYS = {"id", "account_group_id", "party_id", "name", "code",
                  "is_system", "group_name", "nature", "kind",
                  "reverse_charge_default"}                  # plan 0018 E-C4
C1_NATURES = {"asset", "liability", "equity", "income", "expense"}
# Contract v2 (plan 0010 K11): + purchase, sales.
C1_KINDS = {"cash", "bank", "customer", "supplier", "expense", "income", "tax",
            "purchase", "sales", "other", "stock"}   # stock: plan 0012
C2_GROUP_KEYS = {"id", "parent_id", "name", "nature", "is_system",
                 # plan 0015 G1 (additive)
                 "ledger_count", "child_count", "used", "locked_children"}
C3_REQUEST_KEYS = {"kind", "name", "account_group_id", "gstin", "state_code",
                   "reverse_charge_default"}          # plan 0018 E-C4
C3_KINDS = {"bank", "expense", "customer", "supplier"}
C4_REQUEST_KEYS = {"type", "fy_id", "date", "narration", "party_ledger_id",
                   "taxable_value", "gst_rate", "place_of_supply", "amount",
                   "cash_bank_ledger_id", "pay_to", "expense_ledger_id",
                   "items",                      # plan 0012 S5
                   "party_invoice_no", "party_invoice_date",
                   "external_invoice_no",        # plan 0018 A-C1
                   "against_voucher_id", "original_invoice_no",
                   "original_invoice_date", "note_reason",   # plan 0018 B-C3
                   "reverse_charge", "cess_rate"}            # plan 0018 E-C3
# Contract v2 (plan 0010 K9): + balance_checks.
C4_PREVIEW_KEYS = {"type", "voucher_type_id", "voucher_type_name", "date",
                   "lines", "total_debit", "total_credit", "balanced", "tax",
                   "note", "balance_checks",
                   "items", "stock_checks",      # plan 0012 S5
                   "gst", "gst_warnings"}        # plan 0018 A-C1
C4_LINE_KEYS = {"ledger_id", "ledger_name", "role", "debit", "credit",
                "will_create"}
C4_TAX_KEYS = {"split", "cgst", "sgst", "igst", "round_off", "invoice_total",
               "reverse_charge", "cess"}         # plan 0018 E-C3
C4_ROLES = {"party", "nominal", "tax", "round_off", "cash_bank", "expense"}
C4_RATES = {"0", "0.25", "3", "5", "12", "18", "28", "40"}
C5_VOUCHER_KEYS = {"id", "fy_id", "voucher_type_id", "number", "date", "status",
                   "narration", "source", "source_document_id",
                   "source_item_key", "cancelled_by_voucher_id",
                   "reverses_voucher_id", "reversal_voucher_id", "posted_by",
                   "posted_at", "lines",
                   "items",                      # plan 0012 S8
                   "party_invoice_no", "party_invoice_date",
                   "external_invoice_no", "place_of_supply", "party_gstin",
                   "gst_detail_status", "gst_lines",
                   "invoice_no",                 # plan 0018 A-C4
                   "against_voucher_id", "against_voucher_number",
                   "original_invoice_no", "original_invoice_date",
                   "note_reason",                # plan 0018 B-C6
                   "reverse_charge"}             # plan 0018 E-C5


def test_request_schemas_and_enums_are_pinned():
    assert set(LedgerCreateIn.model_fields) == C3_REQUEST_KEYS
    assert set(EntryIntentIn.model_fields) == C4_REQUEST_KEYS
    assert set(ledger_kind.KINDS) == C1_KINDS
    assert set(manual_entry.ENTRY_TYPES) == {"sales", "purchase", "receipt",
                                             "payment", "credit_note",
                                             "debit_note"}      # plan 0018 B
    assert {str(r) for r in manual_entry.GST_RATES} == C4_RATES
    assert set(manual_entry.PLACES_OF_SUPPLY) == {"auto", "intra", "inter"}
    assert set(manual_entry.PAY_TO) == {"party", "expense"}
    from app.services.ledgers import CREATABLE_KINDS
    assert set(CREATABLE_KINDS) == C3_KINDS


def test_response_key_sets_over_the_api(client):
    _org_company(client)
    fy = _create_fy(client)

    ledgers = client.get("/api/v1/ledgers").json()
    assert set(ledgers) == {"ledgers"}
    for x in ledgers["ledgers"]:
        assert set(x) == C1_LEDGER_KEYS
        assert x["nature"] in C1_NATURES and x["kind"] in C1_KINDS

    groups = client.get("/api/v1/account-groups").json()
    assert set(groups) == {"account_groups"}
    assert all(set(g) == C2_GROUP_KEYS for g in groups["account_groups"])

    created = client.post("/api/v1/ledgers",
                          json={"kind": "customer", "name": "Acme Traders",
                                "state_code": "29"})
    assert created.status_code == 201
    assert set(created.json()) == {"ledger"}
    assert set(created.json()["ledger"]) == C1_LEDGER_KEYS

    body = {"type": "sales", "fy_id": fy, "date": "2026-04-30",
            "party_ledger_id": created.json()["ledger"]["id"],
            "taxable_value": "10000.00", "gst_rate": "18",
            "place_of_supply": "auto"}
    pv = client.post("/api/v1/entries/preview", json=body)
    assert pv.status_code == 200 and set(pv.json()) == {"preview"}
    p = pv.json()["preview"]
    assert set(p) == C4_PREVIEW_KEYS and set(p["tax"]) == C4_TAX_KEYS
    for ln in p["lines"]:
        assert set(ln) == C4_LINE_KEYS and ln["role"] in C4_ROLES
        assert (ln["ledger_id"] is None) == ln["will_create"]

    made = client.post("/api/v1/entries", json=body)
    assert made.status_code == 201 and set(made.json()) == {"voucher"}
    v = made.json()["voucher"]
    assert set(v) == C5_VOUCHER_KEYS and v["status"] == "draft"

    bad = client.post("/api/v1/entries/preview", json={**body, "gst_rate": "7"})
    assert bad.status_code == 422 and set(bad.json()) == {"detail"}
    assert isinstance(bad.json()["detail"], str)


# --- C6 worked fixtures -------------------------------------------------------
_PARTY = LedgerFact(uuid.uuid4(), "Party", "customer", "29")
_SUPPLIER = LedgerFact(uuid.uuid4(), "Supplier", "supplier", "27")
_SYSTEM = {c: LedgerFact(uuid.uuid4(), c, "tax") for c in (
    "OUTPUT_CGST", "OUTPUT_SGST", "OUTPUT_IGST", "INPUT_CGST", "INPUT_SGST",
    "INPUT_IGST", "ROUND_OFF")}


def _facts(party, nominal_name):
    return EntryFacts(fy_start=date(2026, 4, 1), fy_end=date(2027, 3, 31),
                      fy_label="2026-27", company_state_code="27",
                      voucher_type_id=uuid.uuid4(), voucher_type_name="x",
                      slots={"party": party}, system=_SYSTEM,
                      nominal_name=nominal_name)


def _intent(etype, party, taxable, rate, pos):
    return parse_intent({"type": etype, "fy_id": str(uuid.uuid4()),
                         "date": "2026-04-30", "party_ledger_id": str(party.id),
                         "taxable_value": taxable, "gst_rate": rate,
                         "place_of_supply": pos})


def _sides(p):
    return [(x["role"], x["debit"], x["credit"]) for x in p["lines"]]


def test_c6_fixture_sales_inter():
    i = _intent("sales", _PARTY, "10000.00", "18", "inter")
    p = compose(i, _facts(_PARTY, i.nominal_spec().name))
    assert p["tax"] == {"split": "igst", "cgst": "0.00", "sgst": "0.00",
                        "igst": "1800.00", "round_off": "0.00",
                        "invoice_total": "11800.00",
                        "reverse_charge": False, "cess": "0.00"}
    assert _sides(p) == [("party", "11800.00", "0.00"),
                         ("nominal", "0.00", "10000.00"),
                         ("tax", "0.00", "1800.00")]
    assert p["total_debit"] == p["total_credit"] == "11800.00"


def test_c6_fixture_purchase_intra_round_off():
    i = _intent("purchase", _SUPPLIER, "999.99", "18", "intra")
    p = compose(i, _facts(_SUPPLIER, i.nominal_spec().name))
    assert p["tax"] == {"split": "cgst_sgst", "cgst": "90.00", "sgst": "90.00",
                        "igst": "0.00", "round_off": "0.01",
                        "invoice_total": "1180.00",
                        "reverse_charge": False, "cess": "0.00"}
    assert _sides(p) == [("nominal", "999.99", "0.00"),
                         ("tax", "90.00", "0.00"), ("tax", "90.00", "0.00"),
                         ("round_off", "0.01", "0.00"),
                         ("party", "0.00", "1180.00")]


def test_c6_fixture_sales_exempt():
    i = _intent("sales", _PARTY, "1000.00", "0", "inter")
    assert i.nominal_spec().name == "Sales exempted"
    p = compose(i, _facts(_PARTY, i.nominal_spec().name))
    assert _sides(p) == [("party", "1000.00", "0.00"),
                         ("nominal", "0.00", "1000.00")]
    assert p["tax"]["invoice_total"] == "1000.00"
    assert p["lines"][1]["ledger_name"] == "Sales exempted"
