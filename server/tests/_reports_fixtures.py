"""Plan 0014 Fixture A (the plan 0012 V1 numbers), built through the API, plus a
service-level handle on the committed books. Shared by the report tests."""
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
