"""Phase C3.5–C3.6 — FY close carry-forward + opening regeneration (Postgres).

  * C3.5 — closing a FY locks its 12 periods, carries balance-sheet ledgers
    forward into the new FY via an ``opening_balance`` voucher (new-FY opening =
    prior-FY closing), and resets P&L ledgers to 0 with the net transferred to
    Retained Earnings.
  * C3.6 — while the prior FY is ``closed`` (not finally locked), an authorised
    prior-period adjustment re-derives the opening voucher; once the FY is
    finally ``locked``, regeneration (and period unlock) is refused.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput
from app.services import fy_close, masters_seed, periods

_APR = dt.date(2026, 4, 10)


def _nominal_ids(db, org_id, company_id):
    groups = repo.SqlAccountGroupRepo(db)
    ledgers = repo.SqlLedgerRepo(db)
    sales = masters_seed.resolve_sales_nominal(
        org_id=org_id, company_id=company_id, rate=18.0, groups=groups,
        ledgers=ledgers)                                 # income (P&L)
    purchase = masters_seed.resolve_purchase_nominal(
        org_id=org_id, company_id=company_id, rate=18.0, groups=groups,
        ledgers=ledgers)                                 # expense (P&L)
    return sales.id, purchase.id


def _fy_net(db, fy_id):
    """ledger_id -> net (debit-credit) over a FY's posted journal."""
    return {b.ledger_id: b.net
            for b in repo.SqlLedgerEntryRepo(db).ledger_balances(fy_id)}


def _setup_prior_fy_with_activity(db, org_id, a):
    """Seed masters + a prior FY with two balanced transactions, so the prior FY
    has BS balances (Debtors/Creditors) and P&L balances (Sales/Purchase)."""
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(a, "JOURNAL")
    led = h.ledgers_by_code(db, a, coa.CODE_SUNDRY_DEBTORS,
                            coa.CODE_SUNDRY_CREDITORS, coa.CODE_RETAINED_EARNINGS)
    sales_id, purchase_id = _nominal_ids(db, org_id, a)

    # T1 (sale): Dr Debtors 1000 / Cr Sales 1000
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR, lines=[
            DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal("1000.00")),
            DraftLineInput(ledger_id=sales_id, credit=Decimal("1000.00"))]).id)
    # T2 (expense): Dr Purchase 300 / Cr Creditors 300
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR, lines=[
            DraftLineInput(ledger_id=purchase_id, debit=Decimal("300.00")),
            DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_CREDITORS], credit=Decimal("300.00"))]).id)
    return fy, jrnl, led, sales_id, purchase_id


# --- C3.5: FY close carries BS forward, closes P&L to retained earnings --------
def test_fy_close_carries_bs_and_zeros_pnl(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, sales_id, purchase_id = _setup_prior_fy_with_activity(db, org_id, a)
    prior_closing = _fy_net(db, fy.id)

    new_fy = h.make_fy(db, org_id, a, start=h.NEXT_START, end=h.NEXT_END,
                       label=h.NEXT_LABEL)
    opening = fy_close.close_financial_year(
        ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
        prior_fy_id=fy.id, new_fy_id=new_fy.id)

    # prior FY now closed, all 12 periods locked
    prior = repo.SqlFinancialYearRepo(db).get(fy.id)
    assert prior.status == "closed"
    assert all(p.status == "locked"
               for p in repo.SqlFinancialPeriodRepo(db).list_for_fy(fy.id))

    # the opening voucher is a posted OPENING_BALANCE voucher dated new FY-start
    assert opening is not None and opening.status == "posted"
    ob_type = repo.SqlVoucherTypeRepo(db).find_by_code(a, "OPENING_BALANCE")
    assert opening.voucher_type_id == ob_type.id
    assert opening.date == h.NEXT_START

    new_open = _fy_net(db, new_fy.id)
    debtors = led[coa.CODE_SUNDRY_DEBTORS]
    creditors = led[coa.CODE_SUNDRY_CREDITORS]
    retained = led[coa.CODE_RETAINED_EARNINGS]

    # BS ledgers carried: new-FY opening == prior-FY closing
    assert new_open[debtors] == prior_closing[debtors] == Decimal("1000.00")
    assert new_open[creditors] == prior_closing[creditors] == Decimal("-300.00")
    # P&L ledgers open at 0 (absent from the new FY's journal)
    assert sales_id not in new_open
    assert purchase_id not in new_open
    # net P&L result (1000 income - 300 expense = 700 profit) → Retained Earnings
    assert new_open[retained] == Decimal("-700.00")      # credit 700 (equity up)
    # the opening voucher itself balances
    entries = repo.SqlLedgerEntryRepo(db).list_for_voucher(opening.id)
    assert sum((e.debit - e.credit for e in entries), Decimal("0.00")) == Decimal("0.00")


# --- C3.5 guard: a FY cannot be closed twice ----------------------------------
def test_cannot_close_twice(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, *_ = _setup_prior_fy_with_activity(db, org_id, a)
    new_fy = h.make_fy(db, org_id, a, start=h.NEXT_START, end=h.NEXT_END,
                       label=h.NEXT_LABEL)
    fy_close.close_financial_year(
        ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
        prior_fy_id=fy.id, new_fy_id=new_fy.id)
    with pytest.raises(fy_close.CloseError):
        fy_close.close_financial_year(
            ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
            prior_fy_id=fy.id, new_fy_id=new_fy.id)


# --- C3.6: opening regenerates while closed, is fixed once finally locked ------
def test_opening_regenerates_while_unlocked_then_fixed(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, sales_id, _purchase_id = _setup_prior_fy_with_activity(db, org_id, a)
    new_fy = h.make_fy(db, org_id, a, start=h.NEXT_START, end=h.NEXT_END,
                       label=h.NEXT_LABEL)
    fy_close.close_financial_year(
        ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
        prior_fy_id=fy.id, new_fy_id=new_fy.id)

    debtors = led[coa.CODE_SUNDRY_DEBTORS]
    assert _fy_net(db, new_fy.id)[debtors] == Decimal("1000.00")

    # Authorised prior-period adjustment: unlock month 1, post Dr Debtors 100 /
    # Cr Sales 100 into the (now closed) prior FY.
    periods.unlock_period(fy_repo=repo.SqlFinancialYearRepo(db),
                          period_repo=repo.SqlFinancialPeriodRepo(db),
                          fy_id=fy.id, month=1)
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR, lines=[
            DraftLineInput(ledger_id=debtors, debit=Decimal("100.00")),
            DraftLineInput(ledger_id=sales_id, credit=Decimal("100.00"))]).id)

    # Regenerate — the new FY's opening now reflects the updated prior closing.
    regenerated = fy_close.regenerate_opening_balance(
        ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
        prior_fy_id=fy.id, new_fy_id=new_fy.id)
    assert regenerated is not None
    assert _fy_net(db, new_fy.id)[debtors] == Decimal("1100.00")

    # Finally lock the prior FY → opening is fixed; regeneration + unlock refused.
    fy_close.lock_financial_year(ports=h.posting_ports(db), fy_id=fy.id)
    assert repo.SqlFinancialYearRepo(db).get(fy.id).status == "locked"
    with pytest.raises(fy_close.CloseError):
        fy_close.regenerate_opening_balance(
            ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
            prior_fy_id=fy.id, new_fy_id=new_fy.id)
    with pytest.raises(periods.PeriodError):
        periods.unlock_period(fy_repo=repo.SqlFinancialYearRepo(db),
                              period_repo=repo.SqlFinancialPeriodRepo(db),
                              fy_id=fy.id, month=1)


# --- the new FY must be the one that follows the year being closed ------------
@pytest.mark.parametrize("target", ["same_year", "gap_year"])
def test_close_only_into_the_following_year(db, set_tenant, target):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy = _setup_prior_fy_with_activity(db, org_id, a)[0]
    gap = h.make_fy(db, org_id, a, start=dt.date(2028, 4, 1),
                    end=dt.date(2029, 3, 31), label="2028-29")
    new_fy_id = fy.id if target == "same_year" else gap.id
    vouchers_before = len(repo.SqlVoucherRepo(db).list_for_company(a))

    with pytest.raises(fy_close.CloseError, match="immediately follow"):
        fy_close.close_financial_year(
            ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
            prior_fy_id=fy.id, new_fy_id=new_fy_id)

    # nothing posted, nothing locked
    assert repo.SqlFinancialYearRepo(db).get(fy.id).status == "open"
    assert len(repo.SqlVoucherRepo(db).list_for_company(a)) == vouchers_before
    assert all(p.status == "open"
               for p in repo.SqlFinancialPeriodRepo(db).list_for_fy(fy.id))
