"""Phase C4.3 — audit trail on every state-changing engine action (Postgres).

Each action (post / cancel / reverse / period lock+unlock / FY close) writes
**exactly one** ``audit_logs`` row carrying the actor and a before/after
snapshot; a posted-voucher correction (cancel/reverse) requires a ``reason`` and
records it. The internal contra posts of cancel/reverse/close are NOT separately
audited (so each top-level action leaves one row). Audit rows are RLS-isolated by
company.
"""
from __future__ import annotations

import datetime as dt
import uuid

import pytest

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.services import audit, corrections, fy_close, periods, posting

_LED = (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)
_APR = dt.date(2026, 4, 10)


def _audit_repo(db):
    return repo.SqlAuditLogRepo(db)


def _rows(db, company_id, **kw):
    return _audit_repo(db).list_for_company(company_id, **kw)


def _setup(db, org_id, company_id):
    h.seed_masters(db, org_id, company_id)
    fy = h.make_fy(db, org_id, company_id)
    jrnl = repo.SqlVoucherTypeRepo(db).find_by_code(company_id, "JOURNAL")
    led = h.ledgers_by_code(db, company_id, *_LED)
    return fy, jrnl, led


def _post_with_audit(db, voucher_id, actor):
    return posting.post_voucher(
        voucher_id=voucher_id, posted_by=actor, audit_repo=_audit_repo(db),
        **h.posting_kwargs(db))


def _actor(db, org_id):
    """A real user row to attribute the action to (actor_user_id FK → users)."""
    return repo.SqlUserRepo(db).create(email=f"u{uuid.uuid4().hex[:8]}@x.com").id


def test_post_writes_one_audit_row(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    actor = _actor(db, org_id)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))

    _post_with_audit(db, v.id, actor)

    rows = _rows(db, a)
    assert len(rows) == 1
    row = rows[0]
    assert row.action == audit.ACTION_POST
    assert row.entity_type == audit.ENTITY_VOUCHER and row.entity_id == v.id
    assert row.actor_user_id == actor
    assert row.before_json["status"] == "draft"
    assert row.after_json["status"] == "posted"
    assert row.after_json["number"] == "J0001"


def test_cancel_writes_one_audit_row_with_reason(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    actor = _actor(db, org_id)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    _post_with_audit(db, v.id, actor)        # 1 row so far (voucher.post)

    corrections.cancel_voucher(
        ports=h.posting_ports(db), voucher_id=v.id, reason="keyed twice",
        posted_by=actor, audit_repo=_audit_repo(db))

    # exactly one NEW row for the cancel action (the internal contra post is
    # NOT separately audited)
    cancel_rows = _rows(db, a, entity_id=v.id)
    cancels = [r for r in cancel_rows if r.action == audit.ACTION_CANCEL]
    assert len(cancels) == 1
    assert cancels[0].reason == "keyed twice"
    assert cancels[0].before_json["status"] == "posted"
    assert cancels[0].after_json["status"] == "cancelled"
    # the whole company log: one post + one cancel, nothing else
    assert sorted(r.action for r in _rows(db, a)) == \
        [audit.ACTION_CANCEL, audit.ACTION_POST]


def test_reverse_writes_one_audit_row_with_reason(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    actor = _actor(db, org_id)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    _post_with_audit(db, v.id, actor)

    corrections.reverse_voucher(
        ports=h.posting_ports(db), voucher_id=v.id,
        reversal_date=dt.date(2026, 5, 2), reason="duplicate entry",
        posted_by=actor, audit_repo=_audit_repo(db))

    reverses = [r for r in _rows(db, a) if r.action == audit.ACTION_REVERSE]
    assert len(reverses) == 1
    assert reverses[0].entity_id == v.id          # audited against the original
    assert reverses[0].reason == "duplicate entry"
    assert reverses[0].after_json["reversal_voucher_id"] is not None


def test_correction_requires_reason_and_writes_no_audit(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    v = h.make_draft(db, org_id, a, fy.id, jrnl.id, date=_APR,
                     lines=h.balanced_lines(led, *_LED))
    _post_with_audit(db, v.id, None)

    for bad in ("", "   ", None):
        with pytest.raises(corrections.CorrectionError):
            corrections.cancel_voucher(ports=h.posting_ports(db),
                                       voucher_id=v.id, reason=bad,
                                       audit_repo=_audit_repo(db))
        with pytest.raises(corrections.CorrectionError):
            corrections.reverse_voucher(ports=h.posting_ports(db),
                                        voucher_id=v.id, reversal_date=_APR,
                                        reason=bad, audit_repo=_audit_repo(db))
    # only the original post row exists — no cancel/reverse row was written
    assert [r.action for r in _rows(db, a)] == [audit.ACTION_POST]


def test_period_lock_unlock_each_write_one_row(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, _jrnl, _led = _setup(db, org_id, a)
    actor = _actor(db, org_id)

    periods.lock_period(fy_repo=repo.SqlFinancialYearRepo(db),
                        period_repo=repo.SqlFinancialPeriodRepo(db),
                        fy_id=fy.id, month=1, actor_user_id=actor,
                        reason="month-end lock", audit_repo=_audit_repo(db))
    periods.unlock_period(fy_repo=repo.SqlFinancialYearRepo(db),
                          period_repo=repo.SqlFinancialPeriodRepo(db),
                          fy_id=fy.id, month=1, actor_user_id=actor,
                          reason="reopen for adj", audit_repo=_audit_repo(db))

    actions = sorted(r.action for r in _rows(db, a))
    assert actions == [audit.ACTION_PERIOD_LOCK, audit.ACTION_PERIOD_UNLOCK]
    lock = next(r for r in _rows(db, a) if r.action == audit.ACTION_PERIOD_LOCK)
    assert lock.before_json["status"] == "open"
    assert lock.after_json["status"] == "locked"
    assert lock.reason == "month-end lock"


def test_fy_close_writes_one_row(db, set_tenant):
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    actor = _actor(db, org_id)
    # one posted voucher so the close generates an opening voucher
    _post_with_audit(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, *_LED)).id, actor)
    new_fy = h.make_fy(db, org_id, a, start=h.NEXT_START, end=h.NEXT_END,
                       label=h.NEXT_LABEL)

    fy_close.close_financial_year(
        ports=h.posting_ports(db), group_repo=repo.SqlAccountGroupRepo(db),
        prior_fy_id=fy.id, new_fy_id=new_fy.id, actor_user_id=actor,
        audit_repo=_audit_repo(db))

    closes = [r for r in _rows(db, a) if r.action == audit.ACTION_FY_CLOSE]
    assert len(closes) == 1                        # the opening post is NOT audited
    assert closes[0].entity_type == audit.ENTITY_FY and closes[0].entity_id == fy.id
    assert closes[0].before_json["status"] == "open"
    assert closes[0].after_json["status"] == "closed"
    assert closes[0].after_json["opening_voucher_id"] is not None


def test_audit_rows_are_company_isolated(db, set_tenant):
    org_id, a, b = h.two_companies(db)
    # write an audit row under company A
    set_tenant(org_id, a)
    fy, jrnl, led = _setup(db, org_id, a)
    _post_with_audit(db, h.make_draft(
        db, org_id, a, fy.id, jrnl.id, date=_APR,
        lines=h.balanced_lines(led, *_LED)).id, None)
    assert len(_rows(db, a)) == 1

    # company B sees none of A's audit rows (RLS)
    set_tenant(org_id, b)
    assert _rows(db, b) == []
