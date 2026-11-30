"""Phase C3.3–C3.4 — cancellation + reversal (contra-only, Postgres).

  * C3.3 — cancellation posts a same-dated contra (net ledger effect = 0), the
    original becomes ``cancelled`` with its number retained + a link; the posted
    journal is never mutated.
  * C3.4 — reversal posts a NEW reversal voucher (own number) with contra lines
    dated the reversal date; the original stays ``posted`` and the two are
    cross-linked; the balance is unwound as of the reversal date.
  * Guards — a draft / already-corrected voucher cannot be cancelled/reversed;
    cancelling into a locked month is refused.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.services import corrections, periods

_LED = (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)
_APR = dt.date(2026, 4, 10)


def _setup(db, org_id, company_id):
    h.seed_masters(db, org_id, company_id)
    fy = h.make_fy(db, org_id, company_id)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(company_id, "JOURNAL")
    led = h.ledgers_by_code(db, company_id, *_LED)
    return fy, jrnl, led


def _net(db, ledger_id, voucher_ids):
    """SUM(debit)-SUM(credit) over the given vouchers' journal for one ledger."""
    entries = []
    er = repo.SqlLedgerEntryRepo(db)
    for vid in voucher_ids:
        entries += [e for e in er.list_for_voucher(vid) if e.ledger_id == ledger_id]
    return sum((e.debit - e.credit for e in entries), Decimal("0.00"))


# --- C3.3: cancellation nets to 0 and marks the original cancelled ------------
def test_cancel_nets_to_zero_and_flags_original(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    original = h.post(db, v.id)
    assert original.number == "J0001"

    result = corrections.cancel_voucher(ports=h.posting_ports(db),
                                        voucher_id=original.id,
                                        reason="entered in error")

    # original: cancelled, number RETAINED, linked to its contra
    assert result.status == "cancelled"
    assert result.number == "J0001"                     # retained, not reused
    contra_id = result.cancelled_by_voucher_id
    assert contra_id is not None
    contra = repo.SqlVoucherRepo(db).get(contra_id)
    assert contra.status == "posted"
    assert contra.number == "J0002"                     # its own gapless number
    assert contra.date == original.date                 # same-dated (cancellation)

    # net ledger effect of original + contra = 0 on every ledger
    both = [original.id, contra_id]
    assert _net(db, led[coa.CODE_SUNDRY_DEBTORS], both) == Decimal("0.00")
    assert _net(db, led[coa.CODE_OUTPUT_CGST], both) == Decimal("0.00")
    # the original journal is untouched (still 2 immutable rows)
    assert len(repo.SqlLedgerEntryRepo(db).list_for_voucher(original.id)) == 2


# --- C3.4: reversal unwinds as of the reversal date; original stays posted -----
def test_reverse_unwinds_and_keeps_original_posted(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    original = h.post(db, v.id)

    rev_date = dt.date(2026, 5, 20)                      # a later month, same FY
    reversal = corrections.reverse_voucher(
        ports=h.posting_ports(db), voucher_id=original.id, reversal_date=rev_date,
        reason="reversed in a later month")

    # a NEW reversal voucher, own number, dated the reversal date
    assert reversal.status == "posted"
    assert reversal.number == "J0002"
    assert reversal.date == rev_date
    assert reversal.reverses_voucher_id == original.id

    # the original is UNCHANGED (still posted) and points at its reversal
    orig = repo.SqlVoucherRepo(db).get(original.id)
    assert orig.status == "posted"
    assert orig.reversal_voucher_id == reversal.id

    # combined balance unwinds to 0; the reversal is dated in month 2 (May)
    both = [original.id, reversal.id]
    assert _net(db, led[coa.CODE_SUNDRY_DEBTORS], both) == Decimal("0.00")
    period2 = repo.SqlFinancialPeriodRepo(db).find(fy.id, 2)
    assert all(e.period_id == period2.id
               for e in repo.SqlLedgerEntryRepo(db).list_for_voucher(reversal.id))


# --- guard: a draft / cancelled voucher cannot be cancelled or reversed -------
def test_cannot_correct_non_posted(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    draft = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                         lines=h.balanced_lines(led, *_LED))

    with pytest.raises(corrections.CorrectionError):
        corrections.cancel_voucher(ports=h.posting_ports(db),
                                   voucher_id=draft.id, reason="x")
    with pytest.raises(corrections.CorrectionError):
        corrections.reverse_voucher(ports=h.posting_ports(db),
                                    voucher_id=draft.id, reversal_date=_APR,
                                    reason="x")

    # and a voucher cannot be reversed twice
    posted = h.post(db, draft.id)
    corrections.reverse_voucher(ports=h.posting_ports(db), voucher_id=posted.id,
                                reversal_date=dt.date(2026, 5, 1), reason="x")
    with pytest.raises(corrections.CorrectionError):
        corrections.reverse_voucher(ports=h.posting_ports(db),
                                    voucher_id=posted.id,
                                    reversal_date=dt.date(2026, 6, 1), reason="x")


# --- guard: cancelling into a locked month is refused -------------------------
def test_cancel_into_locked_month_refused(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    original = h.post(db, v.id)

    periods.lock_period(fy_repo=repo.SqlFinancialYearRepo(db),
                        period_repo=repo.SqlFinancialPeriodRepo(db),
                        fy_id=fy.id, month=1)
    with pytest.raises(corrections.posting.PeriodLocked):
        with db.begin_nested():                  # a refusal rolls back
            corrections.cancel_voucher(ports=h.posting_ports(db),
                                       voucher_id=original.id, reason="x")
    # original untouched — still posted
    assert repo.SqlVoucherRepo(db).get(original.id).status == "posted"


# --- D3.0: the database itself refuses a second reversal ----------------------
def test_second_reversal_of_one_voucher_is_rejected_by_the_database(
        db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    ids = [h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, *_LED)).id).id for _ in range(2)]
    original_id, other_id = ids
    corrections.reverse_voucher(ports=h.posting_ports(db),
                                voucher_id=original_id, reversal_date=_APR,
                                reason="x")

    # a writer that skips the claim still cannot point a second voucher at it
    with pytest.raises(IntegrityError, match="uq_vouchers_reverses_voucher_id"):
        with db.begin_nested():
            repo.SqlVoucherRepo(db).set_reverses_link(other_id, original_id)


# --- guard: a reversed voucher cannot also be cancelled -----------------------
def test_cannot_cancel_a_reversed_voucher(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    original = h.post(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, *_LED)).id)
    reversal = corrections.reverse_voucher(
        ports=h.posting_ports(db), voucher_id=original.id,
        reversal_date=dt.date(2026, 5, 1), reason="x")
    vrepo, entries = repo.SqlVoucherRepo(db), repo.SqlLedgerEntryRepo(db)
    vouchers_before = len(vrepo.list_for_company(a))
    entries_before = len(entries.list_for_company(a))

    with pytest.raises(corrections.CorrectionError, match=str(reversal.id)):
        corrections.cancel_voucher(ports=h.posting_ports(db),
                                   voucher_id=original.id, reason="x")

    # no contra and no extra journal: the reversal is the only unwind
    assert len(vrepo.list_for_company(a)) == vouchers_before
    assert len(entries.list_for_company(a)) == entries_before
    assert vrepo.get(original.id).status == "posted"
    assert _net(db, led[coa.CODE_SUNDRY_DEBTORS],
                [original.id, reversal.id]) == Decimal("0.00")
    # ...and the guarded transition refuses too, for a caller with a stale read
    assert vrepo.mark_cancelled(
        original.id, cancelled_by_voucher_id=reversal.id) == 0
