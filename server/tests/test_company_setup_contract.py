"""Plan 0010 BE9 — contract lock for Company setup (contract_version 1).

Hard-codes the frozen K1/K3/K4/K6/K7/K9 key sets and the K11 kinds from
``memory/plans/0010-company-setup.md``. The frontend's TypeScript types are
copied field-for-field from the same contract, so ANY drift here is a contract
change: do not "fix" this test — follow the plan's contract-change procedure.
"""
from __future__ import annotations

from app.domain import cash_projection, ledger_kind
from app.services import company as company_service

from test_accounting_api import _signin

CONTRACT_VERSION = 1

K1_KEYS = {"company", "books"}
K1_COMPANY_KEYS = {"id", "org_id", "name", "gstin", "state_code", "pan",
                   "registration_type", "address", "pincode", "stock_enabled",
                   "fy_start", "has_posted_vouchers",
                   "gst_filing_frequency"}          # plan 0018 C1
K1_BOOKS_KEYS = {"ready", "current_fy_id", "earliest_fy_id"}
K2_EDITABLE = {"name", "gstin", "state_code", "pan", "registration_type",
               "address", "pincode", "stock_enabled",
               "gst_filing_frequency"}              # plan 0018 C1
K2_REGISTRATION_TYPES = {"Regular", "Composition", "Unregistered"}
K3_KEYS = {"company", "active_company_id", "financial_year"}
K3_FY_KEYS = {"id", "start_date", "end_date", "label", "status"}
K4_FY_KEYS = K3_FY_KEYS | {"is_earliest", "opening"}
K4_OPENING_KEYS = {"status", "voucher_id"}
K4_OPENING_STATUSES = {"none", "posted"}
K6_PERIOD_KEYS = {"id", "fy_id", "month", "status", "locked_by", "locked_at",
                  "start_date", "end_date", "label"}
K7_KEYS = {"fy_id", "editable", "reason_not_editable", "voucher_id", "lines",
           "total_debit", "total_credit", "difference"}
K7_LINE_KEYS = {"ledger_id", "ledger_name", "kind", "nature", "debit", "credit",
                "source"}               # plan 0012 S8
K7_DIFF_KEYS = {"ledger_id", "ledger_name", "debit", "credit"}
K9_KEYS = {"ledger_id", "ledger_name", "kind", "balance_before",
           "balance_after", "lowest_after", "lowest_on", "status", "message"}
K9_STATUSES = {"ok", "warn", "block"}
K11_KINDS = {"cash", "bank", "customer", "supplier", "expense", "income", "tax",
             "purchase", "sales", "other", "stock"}   # stock: plan 0012


def test_enums_are_pinned():
    assert set(ledger_kind.KINDS) == K11_KINDS
    assert set(company_service.EDITABLE_FIELDS) == K2_EDITABLE
    assert set(company_service.REGISTRATION_TYPES) == K2_REGISTRATION_TYPES
    assert {cash_projection.STATUS_OK, cash_projection.STATUS_WARN,
            cash_projection.STATUS_BLOCK} == K9_STATUSES


def test_response_key_sets_over_the_api(client):
    _signin(client, "admin", "admin@x.com")
    org_id = client.post("/api/v1/orgs", json={"name": "Firm"}).json()["org"]["id"]

    # K3
    created = client.post(f"/api/v1/orgs/{org_id}/companies",
                          json={"name": "Sunrise Enterprise",
                                "state_code": "27",
                                "fy_start": "2026-04-01"})
    assert created.status_code == 201, created.text
    assert set(created.json()) == K3_KEYS
    fy = created.json()["financial_year"]
    assert set(fy) == K3_FY_KEYS and fy["label"] == "FY 2026-27"
    fy_id = fy["id"]

    # K1
    k1 = client.get("/api/v1/company").json()
    assert set(k1) == K1_KEYS
    assert set(k1["company"]) == K1_COMPANY_KEYS
    assert set(k1["books"]) == K1_BOOKS_KEYS
    # K2 returns the K1 company object
    patched = client.patch("/api/v1/company", json={"address": "MG Road"})
    assert set(patched.json()) == {"company"}
    assert set(patched.json()["company"]) == K1_COMPANY_KEYS

    # K4
    for f in client.get("/api/v1/financial-years").json()["financial_years"]:
        assert set(f) == K4_FY_KEYS
        assert set(f["opening"]) == K4_OPENING_KEYS
        assert f["opening"]["status"] in K4_OPENING_STATUSES

    # K6
    periods = client.get(f"/api/v1/financial-years/{fy_id}/periods").json()
    assert set(periods) == {"periods"} and len(periods["periods"]) == 12
    for p in periods["periods"]:
        assert set(p) == K6_PERIOD_KEYS

    # K11 over the API
    ledgers = client.get("/api/v1/ledgers").json()["ledgers"]
    assert {x["kind"] for x in ledgers} <= K11_KINDS
    cash = next(x["id"] for x in ledgers if x["code"] == "CASH")
    retained = next(x["id"] for x in ledgers if x["code"] == "RETAINED_EARNINGS")
    expense = client.post("/api/v1/ledgers", json={
        "kind": "expense", "name": "Office Rent"}).json()["ledger"]["id"]

    # K7 (via K8)
    k8 = client.put(f"/api/v1/financial-years/{fy_id}/opening-balances",
                    json={"lines": [
                        {"ledger_id": cash, "debit": "1500.00", "credit": "0.00"},
                        {"ledger_id": retained, "debit": "0.00",
                         "credit": "1000.00"}]})
    assert k8.status_code == 200, k8.text
    assert set(k8.json()) == {"opening"}
    k7 = client.get(f"/api/v1/financial-years/{fy_id}/opening-balances").json()
    assert set(k7) == {"opening"}
    op = k7["opening"]
    assert set(op) == K7_KEYS and set(op["difference"]) == K7_DIFF_KEYS
    for ln in op["lines"]:
        assert set(ln) == K7_LINE_KEYS
    assert op["difference"]["credit"] == "500.00"

    # K9
    pv = client.post("/api/v1/entries/preview", json={
        "type": "payment", "fy_id": fy_id, "date": "2026-12-01",
        "pay_to": "expense", "expense_ledger_id": expense, "amount": "2500.00",
        "cash_bank_ledger_id": cash}).json()["preview"]
    [chk] = pv["balance_checks"]
    assert set(chk) == K9_KEYS
    assert chk["status"] == "block" and chk["kind"] == "cash"
    assert chk["message"] == ("Cash would go ₹1,000.00 below zero on "
                              "1-Dec-2026. Record the cash coming in first.")
