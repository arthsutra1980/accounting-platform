"""Plan 0012 BE7 — FY close / regenerate carry stock (S8, amends ADR-0025 #6).

STOCK_IN_HAND is not carried generically: it opens at the closing stock value
C (one opening item line per item in stock, value = close_value exactly) and
Retained Earnings takes the extra C − O. Balanced; the next FY's trial balance
balances with no double count.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.adapters.persistence import repositories as repo
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput as L
from app.services import fy_close, periods, stock_valuation, trial_balance

from _c3_helpers import NEXT_END, NEXT_LABEL, NEXT_START, make_fy
from test_accounting_api import _create_fy, _org_company
from test_stock_posting import _B

S8_STOCK_KEYS = {"carried_value", "retained_earnings_adjustment",
                 "not_carried"}


# --- over the API: the plan's headline numbers --------------------------------
def _ledger(client, body):
    r = client.post("/api/v1/ledgers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ledger"]["id"]


def _post_entry(client, body):
    v = client.post("/api/v1/entries", json=body)
    assert v.status_code == 201, v.text
    r = client.post(f"/api/v1/vouchers/{v.json()['voucher']['id']}/post")
    assert r.status_code == 200, r.text


def test_close_carries_112000_and_adjusts_retained_earnings(client):
    _org_company(client)
    fy1 = _create_fy(client)
    sup = _ledger(client, {"kind": "supplier", "name": "Bharat Components",
                           "state_code": "27"})
    cus = _ledger(client, {"kind": "customer", "name": "Acme", "state_code": "27"})
    item = client.post("/api/v1/stock-items", json={
        "name": "LED Monitor 24in", "gst_rate": "18", "hsn_sac": "8528"}
    ).json()["item"]["id"]
    assert client.put("/api/v1/stock/opening", json={"lines": [
        {"stock_item_id": item, "qty": "10", "value": "90000.00"}]}
    ).status_code == 200
    _post_entry(client, {"type": "purchase", "fy_id": fy1, "date": "2026-04-05",
                         "party_ledger_id": sup, "items": [
                             {"stock_item_id": item, "qty": "20",
                              "rate": "9500"}]})
    _post_entry(client, {"type": "sales", "fy_id": fy1, "date": "2026-05-02",
                         "party_ledger_id": cus, "items": [
                             {"stock_item_id": item, "qty": "18",
                              "rate": "12000"}]})
    fy2 = client.post("/api/v1/financial-years", json={
        "start_date": "2027-04-01", "end_date": "2028-03-31",
        "label": "2027-28"}).json()["financial_year"]["id"]
    r = client.post(f"/api/v1/financial-years/{fy1}/close",
                    json={"new_fy_id": fy2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["stock"]) == S8_STOCK_KEYS
    assert body["stock"] == {"carried_value": "112000.00",
                             "retained_earnings_adjustment": "22000.00",
                             "not_carried": []}
    lines = {x["ledger_id"]: x for x in body["opening_voucher"]["lines"]}
    led = {x["code"]: x["id"] for x in client.get("/api/v1/ledgers").json()[
        "ledgers"] if x["code"]}
    assert (lines[led["STOCK_IN_HAND"]]["debit"],
            lines[led["STOCK_IN_HAND"]]["credit"]) == ("112000.00", "0.00")
    # P&L: sales 216000 − purchases 190000 = 26000 profit; + 22000 stock
    assert lines[led["RETAINED_EARNINGS"]]["credit"] == "48000.00"
    assert [(x["qty"], x["value"], x["rate"]) for x in
            body["opening_voucher"]["items"]] == [
        ("12.000", "112000.00", "9333.3333")]
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy2}).json()[
        "trial_balance"]
    assert tb["balanced"] is True
    s1 = client.get("/api/v1/stock-items", params={"fy_id": fy2}).json()[
        "stock"]["items"][0]
    assert (s1["open_qty"], s1["open_value"], s1["close_value"]) == (
        "12.000", "112000.00", "112000.00")
    # FY2's opening stock row is not listed as a movement; opening row is 12
    mv = client.get(f"/api/v1/stock-items/{item}/movements",
                    params={"fy_id": fy2}).json()["movements"]
    assert (mv["opening_qty"], mv["rows"], mv["closing_qty"]) == (
        "12.000", [], "12.000")


# --- service level -------------------------------------------------------------
class _C(_B):
    def __init__(self, db, set_tenant):
        super().__init__(db, set_tenant)
        self.fy2 = make_fy(db, self.org, self.co, start=NEXT_START,
                           end=NEXT_END, label=NEXT_LABEL)

    def buy(self, qty, value, date=dt.date(2026, 5, 1), fy=None, item=None):
        item = item or self.item
        fy = fy or self.fy
        d = self._voucher("PURCHASE", fy, date, [
            L(ledger_id=self.led["PUR18"], debit=D(value)),
            L(ledger_id=self.led["SUNDRY_CREDITORS"], credit=D(value))],
            [ItemLineInput(stock_item_id=item.id, qty=D(qty), unit="NOS",
                           rate=D("1"), value=D(value))])
        return self.post(d)

    def sell(self, qty, value, date=dt.date(2026, 6, 1), fy=None, item=None):
        item = item or self.item
        fy = fy or self.fy
        d = self._voucher("SALES", fy, date, [
            L(ledger_id=self.led["SUNDRY_DEBTORS"], debit=D(value)),
            L(ledger_id=self.led["SALES18"], credit=D(value))],
            [ItemLineInput(stock_item_id=item.id, qty=D(qty), unit="NOS",
                           rate=D("1"), value=D(value))])
        return self.post(d)

    def _voucher(self, vt, fy, date, lines, items):
        from app.services import vouchers
        return vouchers.create_draft(
            repo.SqlVoucherRepo(self.db), org_id=self.org, company_id=self.co,
            fy_id=fy.id, voucher_type_id=self.vt[vt], date=date, lines=lines,
            ledger_repo=repo.SqlLedgerRepo(self.db),
            financial_year_repo=repo.SqlFinancialYearRepo(self.db),
            voucher_type_repo=repo.SqlVoucherTypeRepo(self.db), items=items,
            stock_repo=self.stock)

    def close(self, prior=None, new=None):
        prior, new = prior or self.fy, new or self.fy2
        v = fy_close.close_financial_year(
            ports=self.ports(), group_repo=self.groups, prior_fy_id=prior.id,
            new_fy_id=new.id)
        return v, fy_close.stock_summary(prior.id, self.ports())

    def regen(self):
        return fy_close.regenerate_opening_balance(
            ports=self.ports(), group_repo=self.groups, prior_fy_id=self.fy.id,
            new_fy_id=self.fy2.id, reason="adj")

    def sih(self, v):
        return [(ln.debit, ln.credit) for ln in v.lines
                if ln.ledger_id == self.led["STOCK_IN_HAND"]]

    def balanced(self, fy):
        return trial_balance.trial_balance(
            entry_repo=repo.SqlLedgerEntryRepo(self.db),
            ledger_repo=repo.SqlLedgerRepo(self.db),
            account_group_repo=self.groups, fy_id=fy.id).balanced


@pytest.fixture()
def c(db, set_tenant):
    return _C(db, set_tenant)


def test_no_opening_stock_carries_c(c):
    c.buy("5", "500.00")
    v, summary = c.close()
    assert c.sih(v) == [(D("500.00"), D("0.00"))]
    assert summary["retained_earnings_adjustment"] == "500.00"
    assert c.balanced(c.fy2)


def test_close_value_carried_exactly_not_via_avg(c):
    c.buy("30000", "10000.00")
    c.sell("15001", "20000.00")
    v, summary = c.close()
    item_line, = v.items
    assert (item_line.qty, item_line.value) == (D("14999.000"), D("4999.67"))
    assert summary["carried_value"] == "4999.67"
    assert c.sih(v) == [(D("4999.67"), D("0.00"))]
    assert c.balanced(c.fy2)


def test_negative_item_not_carried_and_listed(c):
    pen = c.stock.create_item(org_id=c.org, company_id=c.co, name="Pen",
                              unit="PCS", hsn_sac=None, gst_rate=D("18"),
                              reorder_level=None, created_by=None)
    c.buy("2", "200.00")
    c.sell("3", "50.00", item=pen)
    v, summary = c.close()
    assert [x.stock_item_id for x in v.items] == [c.item.id]
    assert summary["not_carried"] == [{"stock_item_id": str(pen.id),
                                       "name": "Pen", "close_qty": "-3.000"}]


def test_regenerate_twice_is_a_noop_and_follows_a_prior_period_sale(c):
    c.buy("10", "1000.00")
    first, _ = c.close()
    again = c.regen()
    assert again.id == first.id                     # nothing changed
    # a prior-period sale (unlock the month, post, regenerate)
    periods.unlock_period(fy_repo=repo.SqlFinancialYearRepo(c.db),
                          period_repo=repo.SqlFinancialPeriodRepo(c.db),
                          fy_id=c.fy.id, month=12)
    c.sell("4", "800.00", date=dt.date(2027, 3, 10))
    regen = c.regen()
    assert regen.id != first.id
    assert [(x.qty, x.value) for x in regen.items] == [(D("6.000"),
                                                        D("600.00"))]
    assert c.sih(regen) == [(D("600.00"), D("0.00"))]
    assert c.regen().id == regen.id
    v2 = stock_valuation.stock_valuation(c.stock, c.fy2, NEXT_END)[c.item.id]
    assert (v2.open_qty, v2.open_value) == (D("6"), D("600.00"))
    assert c.balanced(c.fy2)


def test_fy3_chain(c):
    c.buy("10", "1000.00")
    c.close()
    c.buy("10", "3000.00", date=dt.date(2027, 5, 1), fy=c.fy2)
    c.sell("5", "5000.00", date=dt.date(2027, 6, 1), fy=c.fy2)
    fy3 = make_fy(c.db, c.org, c.co, start=dt.date(2028, 4, 1),
                  end=dt.date(2029, 3, 31), label="2028-29")
    v, summary = c.close(prior=c.fy2, new=fy3)
    # avail 20 / 4000 → close 15 → 3000.00; O = 1000 → adjustment 2000
    assert [(x.qty, x.value) for x in v.items] == [(D("15.000"),
                                                    D("3000.00"))]
    assert summary == {"carried_value": "3000.00",
                       "retained_earnings_adjustment": "2000.00",
                       "not_carried": []}
    assert c.balanced(fy3)


def test_stock_disabled_company_still_carries(c, db):
    c.buy("2", "300.00")
    db.execute(text("UPDATE companies SET stock_enabled = false WHERE id = :c"),
               {"c": c.co})
    v, summary = c.close()
    assert summary["carried_value"] == "300.00" and len(v.items) == 1
