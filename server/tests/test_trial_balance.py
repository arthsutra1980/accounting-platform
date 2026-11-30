"""Phase C4.1 — ledger balances + trial balance (Postgres).

The trial balance is derived **strictly from the immutable journal**
(``ledger_entries``), nets each ledger onto one side, and must satisfy
``total_debit == total_credit``. Covered: a known fixture yields the expected
per-ledger balances; drafts are invisible (only posted entries count); ``as_of``
confines the balance to a date; the ledger view lists a ledger's entries + net.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.services import trial_balance, vouchers

_DEBTORS = coa.CODE_SUNDRY_DEBTORS
_OUTCGST = coa.CODE_OUTPUT_CGST
_APR = dt.date(2026, 4, 10)
_MAY = dt.date(2026, 5, 20)


def _repos(db):
    return dict(entry_repo=repo.SqlLedgerEntryRepo(db),
                ledger_repo=repo.SqlLedgerRepo(db),
                account_group_repo=repo.SqlAccountGroupRepo(db))


def _setup(db, org_id, company_id):
    h.seed_masters(db, org_id, company_id)
    fy = h.make_fy(db, org_id, company_id)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(company_id, "JOURNAL")
    led = h.ledgers_by_code(db, company_id, _DEBTORS, _OUTCGST)
    return fy, jrnl, led


def test_trial_balance_nets_and_balances(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)

    # V1 (Apr): Dr Debtors 1000 / Cr Output CGST 1000
    v1 = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                      lines=h.balanced_lines(led, _DEBTORS, _OUTCGST, "1000.00"))
    h.post(db, v1.id)
    # V2 (May): Dr Output CGST 300 / Cr Debtors 300  → nets Debtors to 700 Dr
    v2 = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_MAY,
                      lines=h.balanced_lines(led, _OUTCGST, _DEBTORS, "300.00"))
    h.post(db, v2.id)
    # an UNPOSTED draft must NOT affect the trial balance (drafts touch no ledger)
    h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                 lines=h.balanced_lines(led, _DEBTORS, _OUTCGST, "9999.00"))

    report = trial_balance.trial_balance(fy_id=fy.id, **_repos(db))

    assert report.balanced
    assert report.total_debit == Decimal("700.00")
    assert report.total_credit == Decimal("700.00")
    by_code = {ln.code: ln for ln in report.lines}
    assert by_code[_DEBTORS].debit == Decimal("700.00")
    assert by_code[_DEBTORS].credit == Decimal("0.00")
    assert by_code[_OUTCGST].credit == Decimal("700.00")
    assert by_code[_DEBTORS].nature == "asset"
    assert by_code[_OUTCGST].nature == "liability"


def test_trial_balance_as_of_date(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, _DEBTORS, _OUTCGST, "1000.00")).id)
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_MAY,
        lines=h.balanced_lines(led, _OUTCGST, _DEBTORS, "300.00")).id)

    # as-of 30 Apr: only V1 has posted, so Debtors is a full 1000 Dr
    report = trial_balance.trial_balance(
        fy_id=fy.id, as_of=dt.date(2026, 4, 30), **_repos(db))
    assert report.balanced
    by_code = {ln.code: ln for ln in report.lines}
    assert by_code[_DEBTORS].debit == Decimal("1000.00")
    assert by_code[_OUTCGST].credit == Decimal("1000.00")


def test_ledger_view_lists_entries_and_net(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, _DEBTORS, _OUTCGST, "1000.00")).id)
    h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_MAY,
        lines=h.balanced_lines(led, _OUTCGST, _DEBTORS, "300.00")).id)

    view = trial_balance.ledger_view(
        ledger_id=led[_DEBTORS], fy_id=fy.id, **_repos(db))
    assert view.code == _DEBTORS
    assert len(view.entries) == 2               # one Dr (Apr), one Cr (May)
    assert view.total_debit == Decimal("1000.00")
    assert view.total_credit == Decimal("300.00")
    assert view.net == Decimal("700.00")
    # oldest first
    assert view.entries[0].entry_date == _APR
    assert view.entries[1].entry_date == _MAY


def test_empty_company_trial_balance_is_zero_and_balanced(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, _jrnl, _led = _setup(db, org_id, a)
    report = trial_balance.trial_balance(fy_id=fy.id, **_repos(db))
    assert report.lines == []
    assert report.total_debit == Decimal("0.00")
    assert report.total_credit == Decimal("0.00")
    assert report.balanced
