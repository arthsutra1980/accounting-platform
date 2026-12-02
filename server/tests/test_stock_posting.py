"""Plan 0012 BE5 — posting + corrections with item lines.

* posting writes one signed stock row per item line in the same transaction;
* cancel and reverse of Sales, Purchase and Opening each net to zero, every
  undo row pointing at its original (``offsets_entry_id``), keeping its kind;
  a cancelled reversal (contra of a contra) restores the original sign;
* Σ items ≤ nominal posts; a generic PUT edit that shrinks the nominal → 409;
* a failure in the stock insert rolls the ledger entries back too;
* STOCK_IN_HAND on a journal / receipt / payment → 422 at draft and at post;
  item lines on a journal → 422; items with no stock repo → refused;
  an opening whose Stock-in-Hand ≠ Σ item values → 409.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput as L
from app.services import corrections, masters_seed, posting, vouchers

from _c3_helpers import make_fy, posting_kwargs, seed_masters, two_companies

DAY = dt.date(2026, 4, 10)


class _B:
    def __init__(self, db, set_tenant):
        self.db = db
        self.org, self.co, _ = two_companies(db)
        set_tenant(self.org, self.co)
        seed_masters(db, self.org, self.co)
        self.fy = make_fy(db, self.org, self.co)
        self.stock = repo.SqlStockRepo(db)
        self.groups = repo.SqlAccountGroupRepo(db)
        self.led = {c: repo.SqlLedgerRepo(db).find_by_code(self.co, c).id
                    for c in ("SUNDRY_DEBTORS", "SUNDRY_CREDITORS",
                              "OUTPUT_CGST", "OUTPUT_SGST", "INPUT_CGST",
                              "INPUT_SGST", "CASH", "CAPITAL", "STOCK_IN_HAND",
                              "OPENING_DIFF")}
        kw = dict(org_id=self.org, company_id=self.co, rate=18,
                  groups=self.groups, ledgers=repo.SqlLedgerRepo(db))
        self.led["SALES18"] = masters_seed.resolve_sales_nominal(**kw).id
        self.led["PUR18"] = masters_seed.resolve_purchase_nominal(**kw).id
        self.vt = {c: repo.SqlVoucherTypeRepo(db).find_by_code(self.co, c)
                   .id for c in ("SALES", "PURCHASE", "OPENING_BALANCE",
                                 "JOURNAL", "RECEIPT", "PAYMENT")}
        self.item = self.stock.create_item(
            org_id=self.org, company_id=self.co, name="LED", unit="NOS",
            hsn_sac=None, gst_rate=D("18"), reorder_level=None,
            created_by=None)

    def ports(self):
        return corrections.PostingPorts(**posting_kwargs(self.db),
                                        stock_repo=self.stock)

    def draft(self, vt, lines, items=(), date=DAY, check_type=True):
        return vouchers.create_draft(
            repo.SqlVoucherRepo(self.db), org_id=self.org, company_id=self.co,
            fy_id=self.fy.id, voucher_type_id=self.vt[vt], date=date,
            lines=lines, ledger_repo=repo.SqlLedgerRepo(self.db),
            financial_year_repo=repo.SqlFinancialYearRepo(self.db),
            voucher_type_repo=(repo.SqlVoucherTypeRepo(self.db)
                               if check_type else None),
            items=list(items), stock_repo=self.stock)

    def post(self, v, **kw):
        args = dict(posting_kwargs(self.db), stock_repo=self.stock,
                    account_group_repo=self.groups)
        args.update(kw)
        return posting.post_voucher(voucher_id=v.id, **args)

    def items(self, qty="2", value="1000.00"):
        return [ItemLineInput(stock_item_id=self.item.id, qty=D(qty),
                              unit="NOS", rate=D(value) / D(qty),
                              value=D(value), gst_rate=D("18"))]

    def sale(self, value="1000.00", nominal="1000.00"):
        tax = (D(nominal) * D("0.09")).quantize(D("0.01"))
        total = D(nominal) + 2 * tax
        return self.draft("SALES", [
            L(ledger_id=self.led["SUNDRY_DEBTORS"], debit=total),
            L(ledger_id=self.led["SALES18"], credit=D(nominal)),
            L(ledger_id=self.led["OUTPUT_CGST"], credit=tax),
            L(ledger_id=self.led["OUTPUT_SGST"], credit=tax)],
            self.items(value=value))

    def purchase(self, value="1000.00"):
        return self.draft("PURCHASE", [
            L(ledger_id=self.led["PUR18"], debit=D(value)),
            L(ledger_id=self.led["SUNDRY_CREDITORS"], credit=D(value))],
            self.items(qty="4", value=value))

    def opening(self, value="900.00"):
        return self.draft("OPENING_BALANCE", [
            L(ledger_id=self.led["STOCK_IN_HAND"], debit=D(value)),
            L(ledger_id=self.led["OPENING_DIFF"], credit=D(value))],
            self.items(qty="9", value=value), date=self.fy.start_date)

    def rows(self, voucher_id):
        return self.stock.entries_for_voucher(voucher_id)

    def net(self):
        tot = self.stock.totals(self.fy.id)
        return [(t.open_qty, t.pur_qty, t.sales_qty) for t in tot]


@pytest.fixture()
def b(db, set_tenant):
    return _B(db, set_tenant)


@pytest.mark.parametrize("make,kind,sign", [
    ("sale", "sales", -1), ("purchase", "purchase", 1),
    ("opening", "opening", 1)])
@pytest.mark.parametrize("how", ["cancel", "reverse"])
def test_cancel_and_reverse_net_to_zero(b, make, kind, sign, how):
    v = b.post(getattr(b, make)())
    orig, = b.rows(v.id)
    assert orig.kind == kind and (orig.qty > 0) == (sign > 0)
    if how == "cancel":
        done = corrections.cancel_voucher(ports=b.ports(), voucher_id=v.id,
                                          reason="mistake")
        contra_id = done.cancelled_by_voucher_id
    else:
        contra_id = corrections.reverse_voucher(
            ports=b.ports(), voucher_id=v.id, reversal_date=dt.date(2026, 6, 1),
            reason="returned").id
    undo, = b.rows(contra_id)
    assert (undo.kind, undo.qty, undo.value, undo.offsets_entry_id) == (
        kind, -orig.qty, -orig.value, orig.id)
    contra = repo.SqlVoucherRepo(b.db).get(contra_id)
    assert [(x.is_contra, x.qty) for x in contra.items] == [(True, orig.qty.copy_abs())]
    assert b.net() == [(D(0), D(0), D(0))]


def test_cancelled_reversal_restores_the_original(b):
    v = b.post(b.purchase())
    rev = corrections.reverse_voucher(ports=b.ports(), voucher_id=v.id,
                                      reversal_date=dt.date(2026, 5, 1),
                                      reason="r")
    corrections.cancel_voucher(ports=b.ports(), voucher_id=rev.id, reason="c")
    rows = b.stock.entries_for_item(b.item.id, b.fy.id)
    assert sorted(r.qty for r in rows) == [D("-4"), D("4"), D("4")]
    assert b.net() == [(D(0), D(4), D(0))]


def test_items_below_nominal_post_and_invariant_after_edit(b):
    v = b.post(b.sale(value="600.00", nominal="1000.00"))   # rest non-stock
    assert b.rows(v.id)[0].value == D("-600.00")
    d = b.sale()
    vouchers.edit_draft(repo.SqlVoucherRepo(b.db), d.id, lines=[
        L(ledger_id=b.led["SUNDRY_DEBTORS"], debit=D("999.99")),
        L(ledger_id=b.led["SALES18"], credit=D("999.99"))],
        ledger_repo=repo.SqlLedgerRepo(b.db))
    with pytest.raises(posting.ItemInvariant) as exc:
        b.post(repo.SqlVoucherRepo(b.db).get(d.id))
    assert str(exc.value) == (
        "Item lines total ₹1000.00 but the sales lines total only ₹999.99")


def test_stock_insert_failure_rolls_back_the_ledger(b, monkeypatch):
    d = b.purchase()

    def boom(**kw):
        raise RuntimeError("disk full")
    monkeypatch.setattr(b.stock, "add_entries", boom)
    with pytest.raises(RuntimeError):
        with b.db.begin_nested():
            b.post(d)
    assert repo.SqlVoucherRepo(b.db).get(d.id).status == "draft"
    assert b.db.execute(text("SELECT count(*) FROM ledger_entries WHERE "
                             "voucher_id = :v"), {"v": d.id}).scalar() == 0


@pytest.mark.parametrize("vt", ["JOURNAL", "RECEIPT", "PAYMENT"])
def test_stock_in_hand_only_on_openings(b, vt):
    lines = [L(ledger_id=b.led["STOCK_IN_HAND"], debit=D("10.00")),
             L(ledger_id=b.led["CAPITAL"], credit=D("10.00"))]
    with pytest.raises(vouchers.StockInHandLine,
                       match="Stock-in-Hand is set from stock items"):
        b.draft(vt, lines)
    # a draft that slipped past (no type check) is still refused at post
    d = b.draft(vt, lines, check_type=False)
    with pytest.raises(posting.StockInHandRefused,
                       match="Stock-in-Hand is set from stock items"):
        b.post(d)
    # and a generic edit cannot add it either
    ok = b.draft(vt, [L(ledger_id=b.led["CASH"], debit=D("1.00")),
                      L(ledger_id=b.led["CAPITAL"], credit=D("1.00"))])
    with pytest.raises(vouchers.StockInHandLine):
        vouchers.edit_draft(repo.SqlVoucherRepo(b.db), ok.id, lines=lines,
                            ledger_repo=repo.SqlLedgerRepo(b.db),
                            voucher_type_repo=repo.SqlVoucherTypeRepo(b.db))


def test_items_on_a_journal_refused(b):
    d = b.draft("JOURNAL", [L(ledger_id=b.led["CASH"], debit=D("1.00")),
                            L(ledger_id=b.led["CAPITAL"], credit=D("1.00"))],
                b.items())
    with pytest.raises(posting.ItemLinesNotAllowed,
                       match="Item lines are only allowed on Sales and "
                             "Purchase"):
        b.post(d)


def test_items_without_stock_repo_refused(b):
    d = b.purchase()
    with pytest.raises(posting.PostingError, match="no stock repository"):
        b.post(d, stock_repo=None)
    with pytest.raises(vouchers.VoucherValidationError):
        vouchers.create_draft(
            repo.SqlVoucherRepo(b.db), org_id=b.org, company_id=b.co,
            fy_id=b.fy.id, voucher_type_id=b.vt["PURCHASE"], date=DAY,
            lines=[L(ledger_id=b.led["CASH"], debit=D("1.00")),
                   L(ledger_id=b.led["CAPITAL"], credit=D("1.00"))],
            items=b.items())


def test_opening_sum_check(b):
    d = b.draft("OPENING_BALANCE", [
        L(ledger_id=b.led["STOCK_IN_HAND"], debit=D("800.00")),
        L(ledger_id=b.led["OPENING_DIFF"], credit=D("800.00"))],
        b.items(qty="9", value="900.00"), date=b.fy.start_date)
    with pytest.raises(posting.OpeningStockMismatch,
                       match="Opening stock lines don't add up"):
        b.post(d)


def test_post_over_the_api_maps_errors(client):
    """Journal to Stock-in-Hand over the API → 422 (draft) — V1's check."""
    from test_accounting_api import (_create_fy, _journal_type,
                                     _ledgers_by_code, _org_company)
    _org_company(client)
    fy = _create_fy(client)
    led = _ledgers_by_code(client)
    r = client.post("/api/v1/vouchers", json={
        "fy_id": fy, "voucher_type_id": _journal_type(client),
        "date": "2026-04-10", "lines": [
            {"ledger_id": led[coa.CODE_STOCK_IN_HAND], "debit": "5.00"},
            {"ledger_id": led["CAPITAL"], "credit": "5.00"}]})
    assert (r.status_code, r.json()["detail"]) == (
        422, "Stock-in-Hand is set from stock items")
