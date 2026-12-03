"""Plan 0014 Fixtures A (the plan 0012 V1 numbers) and B (edge cases), built
through the API, plus a service-level handle on the committed books. Shared by
the report tests."""
from __future__ import annotations

import uuid
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.services import reports

from test_accounting_api import GSTIN_B, _create_fy, _org_company

ITEM = "LED Monitor 24in"


def ledger(client, body):
    r = client.post("/api/v1/ledgers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ledger"]["id"]


def entry(client, body):
    """Create + post one entry; returns the posted voucher."""
    v = client.post("/api/v1/entries", json=body)
    assert v.status_code == 201, v.text
    r = client.post(f"/api/v1/vouchers/{v.json()['voucher']['id']}/post")
    assert r.status_code == 200, r.text
    return r.json()["voucher"]


def cancel(client, voucher_id):
    r = client.post(f"/api/v1/vouchers/{voucher_id}/cancel",
                    json={"reason": "mistake"})
    assert r.status_code == 200, r.text


def reverse(client, voucher_id, day):
    r = client.post(f"/api/v1/vouchers/{voucher_id}/reverse",
                    json={"reversal_date": day, "reason": "mistake"})
    assert r.status_code == 200, r.text


class FixtureA:
    """Company GSTIN 29, FY 2026-27, stock on: OB0001 (10 / ₹90,000), P0001,
    S0001, S0002 cancelled by S0003."""

    def __init__(self, client):
        self.client = client
        org, company = _org_company(client, gstin=GSTIN_B)
        self.org, self.co = uuid.UUID(org), uuid.UUID(company)
        self.fy = _create_fy(client)
        self.supplier = ledger(client, {
            "kind": "supplier", "name": "Bharat Components",
            "state_code": "29"})
        self.acme = ledger(client, {"kind": "customer", "name": "Acme Traders",
                                    "state_code": "29"})
        r = client.post("/api/v1/stock-items", json={
            "name": ITEM, "unit": "NOS", "gst_rate": "18"})
        assert r.status_code == 201, r.text
        self.item = r.json()["item"]["id"]
        r = client.put("/api/v1/stock/opening", json={"lines": [
            {"stock_item_id": self.item, "qty": "10", "value": "90000.00"}]})
        assert r.status_code == 200, r.text
        self.p1 = self.trade("purchase", "2026-11-05", "20", "9500")
        self.s1 = self.trade("sales", "2026-11-10", "18", "12000")
        self.s2 = self.trade("sales", "2026-11-15", "15", "12000")
        cancel(client, self.s2["id"])

    def trade(self, kind, day, qty, rate, *, party=None, item=None):
        party = party or (self.supplier if kind == "purchase" else self.acme)
        return entry(self.client, {
            "type": kind, "fy_id": self.fy, "date": day,
            "party_ledger_id": party, "items": [
                {"stock_item_id": item or self.item, "qty": qty,
                 "rate": rate}]})


def report(client, path, **params):
    """The body of ``GET /reports/<path>``."""
    r = client.get(f"/api/v1/reports/{path}", params=params)
    assert r.status_code == 200, r.text
    return r.json()[path.replace("-", "_")]


class FixtureB(FixtureA):
    """Fixture A plus: a cash receipt and cash rent, a sale rounding off by
    Cr 0.01, P0001 reversed (P0002), an item below zero mid-November, an
    overdrawn bank and a customer advance."""

    def __init__(self, client):
        super().__init__(client)
        rows = client.get("/api/v1/ledgers").json()["ledgers"]
        self.cash = next(x["id"] for x in rows if x["code"] == "CASH")
        self.rent = ledger(client, {"kind": "expense", "name": "Rent"})
        self.bank = ledger(client, {"kind": "bank", "name": "HDFC Current"})
        self.zed = ledger(client, {"kind": "customer", "name": "Zed Retail",
                                   "state_code": "29"})
        self.receipt(self.acme, "100000.00", "2026-12-01")
        entry(client, {"type": "payment", "fy_id": self.fy,
                       "date": "2026-12-02", "pay_to": "expense",
                       "expense_ledger_id": self.rent, "amount": "5000.00",
                       "cash_bank_ledger_id": self.cash})
        entry(client, {"type": "sales", "fy_id": self.fy,
                       "date": "2026-12-02", "party_ledger_id": self.acme,
                       "taxable_value": "999.99", "gst_rate": "18",
                       "place_of_supply": "auto"})
        self.november_before_reversal = report(
            client, "profit-and-loss", fy_id=self.fy,
            **{"from": "2026-11-01", "to": "2026-11-30"})
        reverse(client, self.p1["id"], "2026-12-03")
        r = client.post("/api/v1/stock-items",
                        json={"name": "Cable", "gst_rate": "18"})
        assert r.status_code == 201, r.text
        self.cable = r.json()["item"]["id"]
        self.trade("sales", "2026-11-20", "5", "100", item=self.cable)
        self.trade("purchase", "2026-11-25", "10", "80", item=self.cable)
        entry(client, {"type": "payment", "fy_id": self.fy,
                       "date": "2026-12-04", "pay_to": "party",
                       "party_ledger_id": self.supplier, "amount": "10000.00",
                       "cash_bank_ledger_id": self.bank})
        self.receipt(self.zed, "2000.00", "2026-12-05")

    def receipt(self, party, amount, day):
        return entry(self.client, {
            "type": "receipt", "fy_id": self.fy, "date": day,
            "party_ledger_id": party, "amount": amount,
            "cash_bank_ledger_id": self.cash})


@contextmanager
def services(engine, org_id, company_id, fy_id):
    """``(ReportPorts, FinancialYear)`` on a fresh RLS-scoped session."""
    with Session(engine) as s, s.begin():
        set_rls_context(s, org_id, company_id)
        ports = reports.ReportPorts(
            entry_repo=repo.SqlLedgerEntryRepo(s),
            ledger_repo=repo.SqlLedgerRepo(s),
            group_repo=repo.SqlAccountGroupRepo(s),
            stock_repo=repo.SqlStockRepo(s),
            company_repo=repo.SqlCompanyRepo(s))
        yield ports, repo.SqlFinancialYearRepo(s).get(uuid.UUID(str(fy_id)))
