"""Phase C3.1–C3.2 — monthly periods + period-lock enforcement (Postgres, RLS).

  * C3.1 — creating a FY yields 12 open monthly periods.
  * C3.2 — posting into a locked month is refused (and writes nothing); an
    authorised unlock then allows it. The lock records who/when (``locked_by`` /
    ``locked_at``) — the ``audit_logs`` row is a C4 hook (table built in C4).
  * RLS — periods are invisible across companies.
"""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.services import periods, posting

_LED = (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)


# --- C3.1: a new FY yields 12 open monthly periods ----------------------------
def test_new_fy_seeds_twelve_open_periods(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)

    rows = repo.SqlFinancialPeriodRepo(db).list_for_fy(fy.id)
    assert [p.month for p in rows] == list(range(1, 13))
    assert all(p.status == "open" for p in rows)
    assert len({p.id for p in rows}) == 12


# --- C3.2: posting into a locked month is refused, then allowed after unlock ---
def test_locked_month_refuses_post_then_unlock_allows(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(a, "JOURNAL")
    led = h.ledgers_by_code(db, a, *_LED)
    actor = None

    # Lock month 1 (April 2026). An authorised role would do this; authz is C4.
    locked = periods.lock_period(
        fy_repo=repo.SqlFinancialYearRepo(db),
        period_repo=repo.SqlFinancialPeriodRepo(db), fy_id=fy.id, month=1,
        actor_user_id=actor, reason="GSTR-3B filed")
    assert locked.status == "locked"
    assert locked.locked_at is not None        # audit stand-in (audit_logs = C4)

    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=dt.date(2026, 4, 10),
                     lines=h.balanced_lines(led, *_LED))

    with pytest.raises(posting.PeriodLocked):
        h.post(db, v.id)
    # nothing written — still a numberless draft, no journal
    again = repo.SqlVoucherRepo(db).get(v.id)
    assert again.status == "draft" and again.number is None
    assert repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id) == []

    # Authorised unlock → the same post now succeeds and stamps the period.
    reopened = periods.unlock_period(
        fy_repo=repo.SqlFinancialYearRepo(db),
        period_repo=repo.SqlFinancialPeriodRepo(db), fy_id=fy.id, month=1,
        actor_user_id=actor)
    assert reopened.status == "open" and reopened.locked_at is None

    posted = h.post(db, v.id)
    assert posted.status == "posted" and posted.number == "J0001"
    entries = repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id)
    assert entries and all(e.period_id == reopened.id for e in entries)


# --- C3.2: a post into an OPEN month is unaffected ----------------------------
def test_open_month_posts_normally(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(a, "JOURNAL")
    led = h.ledgers_by_code(db, a, *_LED)

    # March 2027 = month 12 of FY 2026-27, open.
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=dt.date(2027, 3, 15),
                     lines=h.balanced_lines(led, *_LED))
    posted = h.post(db, v.id)
    period12 = repo.SqlFinancialPeriodRepo(db).find(fy.id, 12)
    entries = repo.SqlLedgerEntryRepo(db).list_for_voucher(posted.id)
    assert all(e.period_id == period12.id for e in entries)


# --- RLS: periods are invisible across companies ------------------------------
def test_rls_blocks_cross_company_periods(db, set_tenant):
    org_id, a, b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)

    set_tenant(org_id, b)
    assert repo.SqlFinancialPeriodRepo(db).list_for_fy(fy.id) == []
    count = db.execute(
        text("SELECT count(*) FROM financial_periods WHERE fy_id=:f"),
        {"f": fy.id}).scalar()
    assert count == 0
