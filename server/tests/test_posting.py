"""Phase C2 — the posting engine. One test per C2 ``_accept:`` criterion, against
Postgres under the request RLS context (``set_tenant``). The ``db`` fixture rolls
everything back; posting runs inside that one transaction (its real unit of work).

Covered:
  * C2.2 — a number is assigned at POST (not before); consecutive posts of a
    series are gapless; a rolled-back post releases its number (no gap). (True
    cross-connection concurrency is proven in ``test_posting_concurrency``.)
  * C2.3 — posting writes one immutable journal mirroring the draft; posting
    twice posts once (the 2nd call is a no-op returning the same result).
  * C2.4 — an unbalanced voucher (or a bad ledger ref) raises and writes nothing
    (the whole transaction rolls back).
  * C2.5 — a direct UPDATE or DELETE on a posted entry fails (immutability).
  * RLS — a posted journal is invisible across companies.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput
from app.services import masters_seed, posting, vouchers

_DATE = dt.date(2026, 4, 10)


def _two_companies(db):
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="Posting Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def _tenant(db, org_id, company_id):
    """Seed masters + an FY under the company's RLS context; return
    (fy, journal_vtype, ledgers-by-code)."""
    groups = repo.SqlAccountGroupRepo(db)
    ledgers = repo.SqlLedgerRepo(db)
    vtypes = repo.SqlVoucherTypeRepo(db)
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id, groups=groups, ledgers=ledgers,
        voucher_types=vtypes)
    fy = repo.SqlFinancialYearRepo(db).create(
        org_id=org_id, company_id=company_id, start_date=dt.date(2026, 4, 1),
        end_date=dt.date(2027, 3, 31), label="2026-27")
    journal = vtypes.find_by_code(company_id, "JOURNAL")   # prefix "J", width 4
    led = {c: ledgers.find_by_code(company_id, c).id
           for c in (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST,
                     coa.CODE_ROUND_OFF)}
    return fy, journal, led


def _posting_repos(db):
    return dict(
        voucher_repo=repo.SqlVoucherRepo(db),
        numbering_repo=repo.SqlNumberingRepo(db),
        entry_repo=repo.SqlLedgerEntryRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db),
        period_repo=repo.SqlFinancialPeriodRepo(db))


def _balanced_lines(led, amount="100.00"):
    return [
        DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal(amount)),
        DraftLineInput(ledger_id=led[coa.CODE_OUTPUT_CGST], credit=Decimal(amount)),
    ]


def _draft(db, org_id, company_id, fy, jrnl, led, amount="100.00"):
    return vouchers.create_draft(
        repo.SqlVoucherRepo(db), org_id=org_id, company_id=company_id,
        fy_id=fy.id, voucher_type_id=jrnl.id, date=_DATE,
        lines=_balanced_lines(led, amount))


# --- C2.2 / C2.3: posting assigns a number + writes the immutable journal -----
def test_post_assigns_number_and_writes_journal(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    v = _draft(db, org_id, a, fy, jrnl, led)
    assert v.number is None                       # no number on a draft (C2.2)

    posted = posting.post_voucher(voucher_id=v.id, **_posting_repos(db))

    assert posted.status == "posted"
    assert posted.number == "J0001"               # prefix + zero-pad (width 4)
    assert posted.posted_at is not None
    entries = repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id)
    assert len(entries) == 2
    assert {(e.line_no, e.debit, e.credit) for e in entries} == {
        (1, Decimal("100.00"), Decimal("0.00")),
        (2, Decimal("0.00"), Decimal("100.00"))}
    # journal mirrors the draft ledgers + carries posting metadata
    assert {e.ledger_id for e in entries} == {
        led[coa.CODE_SUNDRY_DEBTORS], led[coa.CODE_OUTPUT_CGST]}
    assert all(e.entry_date == _DATE and e.fy_id == fy.id for e in entries)
    # C3 wires periods: every entry is stamped with the resolved monthly period
    # (April 2026 → month 1 of FY 2026-27).
    period = repo.SqlFinancialPeriodRepo(db).find(fy.id, 1)
    assert period is not None
    assert all(e.period_id == period.id for e in entries)


# --- C2.2: consecutive posts of a series are gapless --------------------------
def test_numbers_are_consecutive_and_gapless(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)

    n1 = posting.post_voucher(
        voucher_id=_draft(db, org_id, a, fy, jrnl, led).id,
        **_posting_repos(db)).number
    n2 = posting.post_voucher(
        voucher_id=_draft(db, org_id, a, fy, jrnl, led).id,
        **_posting_repos(db)).number
    n3 = posting.post_voucher(
        voucher_id=_draft(db, org_id, a, fy, jrnl, led).id,
        **_posting_repos(db)).number
    assert [n1, n2, n3] == ["J0001", "J0002", "J0003"]


# --- C2.2: a rolled-back post leaves no gap (the number is released) ----------
def test_rolled_back_post_leaves_no_gap(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)

    first = posting.post_voucher(
        voucher_id=_draft(db, org_id, a, fy, jrnl, led).id, **_posting_repos(db))
    assert first.number == "J0001"

    # A post that gets rolled back (simulated via a SAVEPOINT) must not burn its
    # number — the increment lives in the (here aborted) transaction.
    rolled = _draft(db, org_id, a, fy, jrnl, led)
    sp = db.begin_nested()
    burned = posting.post_voucher(voucher_id=rolled.id, **_posting_repos(db))
    assert burned.number == "J0002"
    sp.rollback()

    # the next real post reuses J0002 — no gap from the rolled-back attempt
    nxt = posting.post_voucher(
        voucher_id=_draft(db, org_id, a, fy, jrnl, led).id, **_posting_repos(db))
    assert nxt.number == "J0002"


# --- C2.3: posting twice posts once (2nd call is an idempotent no-op) ---------
def test_double_post_is_idempotent(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    v = _draft(db, org_id, a, fy, jrnl, led)

    first = posting.post_voucher(voucher_id=v.id, **_posting_repos(db))
    second = posting.post_voucher(voucher_id=v.id, **_posting_repos(db))

    # same result: same number, same posted status/stamp
    assert second.number == first.number == "J0001"
    assert second.status == "posted"
    assert second.posted_at == first.posted_at
    # and only ONE journal was written (no duplicate set)
    assert len(repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id)) == 2


# --- C2.4: an unbalanced voucher raises and writes nothing --------------------
def test_unbalanced_post_refused_writes_nothing(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    # SUM(debit)=100 != SUM(credit)=60 → unbalanced
    v = vouchers.create_draft(
        repo.SqlVoucherRepo(db), org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=[
            DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal("100.00")),
            DraftLineInput(ledger_id=led[coa.CODE_OUTPUT_CGST], credit=Decimal("60.00")),
        ])

    with pytest.raises(posting.UnbalancedVoucher):
        posting.post_voucher(voucher_id=v.id, **_posting_repos(db))

    # nothing written: no journal, voucher still a numberless draft, no sequence
    assert repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id) == []
    again = repo.SqlVoucherRepo(db).get(v.id)
    assert again.status == "draft" and again.number is None
    seq_rows = db.execute(
        text("SELECT count(*) FROM voucher_number_sequences "
             "WHERE company_id=:c"), {"c": a}).scalar()
    assert seq_rows == 0


# --- C2.4: a non-draft voucher cannot be posted ------------------------------
def test_cannot_post_non_draft(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    v = _draft(db, org_id, a, fy, jrnl, led)
    # flip to a non-draft/non-posted status directly (cancel/reverse are C3)
    db.execute(text("UPDATE vouchers SET status='cancelled' WHERE id=:i"),
               {"i": v.id})
    with pytest.raises(posting.PostingError):
        posting.post_voucher(voucher_id=v.id, **_posting_repos(db))


# --- C2.5: a posted entry cannot be UPDATEd or DELETEd (immutability guard) ---
def test_posted_entry_is_immutable(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    v = _draft(db, org_id, a, fy, jrnl, led)
    posting.post_voucher(voucher_id=v.id, **_posting_repos(db))
    entry_id = repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id)[0].id

    # direct UPDATE is rejected by the trigger (wrapped in a SAVEPOINT so the
    # outer txn stays usable for the follow-up assertions)
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(text("UPDATE ledger_entries SET debit=999 WHERE id=:i"),
                       {"i": entry_id})
    # direct DELETE is rejected too
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(text("DELETE FROM ledger_entries WHERE id=:i"),
                       {"i": entry_id})
    # the row is unchanged and still present
    row = db.execute(
        text("SELECT debit FROM ledger_entries WHERE id=:i"),
        {"i": entry_id}).scalar()
    assert row == Decimal("100.00")


# --- RLS: a posted journal is invisible across companies ----------------------
def test_rls_blocks_cross_company_ledger_entries(db, set_tenant):
    org_id, a, b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _tenant(db, org_id, a)
    v = _draft(db, org_id, a, fy, jrnl, led)
    posting.post_voucher(voucher_id=v.id, **_posting_repos(db))

    set_tenant(org_id, b)
    assert repo.SqlLedgerEntryRepo(db).list_for_voucher(v.id) == []
    assert repo.SqlLedgerEntryRepo(db).list_for_company(a) == []
    count = db.execute(
        text("SELECT count(*) FROM ledger_entries WHERE voucher_id=:i"),
        {"i": v.id}).scalar()
    assert count == 0
