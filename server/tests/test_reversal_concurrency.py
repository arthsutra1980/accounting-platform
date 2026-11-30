"""Plan 0005 D3.0 — concurrent corrections of one voucher (real txns).

Both threads are held at a barrier AFTER they have read the original as not yet
corrected, so each run exercises the real race. Exactly one may correct it.
Skips when ``TEST_DATABASE_URL`` is unset.
"""
from __future__ import annotations

import datetime as dt
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import pytest
from sqlalchemy import text

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import (make_engine, make_session_factory,
                                         set_rls_context)
from app.domain import coa
from app.services import corrections
from test_posting_concurrency import fresh_db_url  # noqa: F401

_LED = (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)


class _GatedVoucherRepo(repo.SqlVoucherRepo):
    """Waits for the other thread once the contra draft exists; the thread given
    an ``after`` event then also waits for the other one to finish."""

    def __init__(self, session, gate: threading.Barrier,
                 after: Optional[threading.Event] = None) -> None:
        super().__init__(session)
        self._gate = gate
        self._after = after

    def create_draft(self, **kwargs):
        draft = super().create_draft(**kwargs)
        self._gate.wait(timeout=30)
        if self._after is not None:
            assert self._after.wait(timeout=30)
        return draft


def _reverse(ports, voucher_id):
    return corrections.reverse_voucher(
        ports=ports, voucher_id=voucher_id, reversal_date=dt.date(2026, 5, 1),
        reason="race")


def _cancel(ports, voucher_id):
    return corrections.cancel_voucher(ports=ports, voucher_id=voucher_id,
                                      reason="race")


# ``first`` = which action commits while the other still holds its stale read;
# None = both run on freely, contending for the same locks.
@pytest.mark.parametrize("actions,first", [
    ((_reverse, _reverse), None),
    ((_cancel, _reverse), 0),
    ((_cancel, _reverse), 1),
    ((_cancel, _reverse), None),
    ((_cancel, _cancel), None),
], ids=["reverse-reverse", "cancel-wins", "reverse-wins", "cancel-reverse",
        "cancel-cancel"])
def test_concurrent_corrections_apply_exactly_one(
        fresh_db_url, actions, first):  # noqa: F811
    engine = make_engine(fresh_db_url)
    factory = make_session_factory(engine)

    with factory() as s:
        s.begin()
        org = repo.SqlOrgRepo(s).create(name="Concurrency Firm")
        company = repo.SqlCompanyRepo(s).create(org.id,
                                                {"name": "Co", "gstin": ""})
        org_id, company_id = org.id, company.id
        set_rls_context(s, org_id, company_id)
        h.seed_masters(s, org_id, company_id)
        fy = h.make_fy(s, org_id, company_id)
        jrnl = repo.SqlVoucherTypeRepo(s).find_by_code(company_id, "JOURNAL")
        led = h.ledgers_by_code(s, company_id, *_LED)
        draft = h.make_draft(s, org_id, company_id, fy.id, jrnl.id,
                             date=dt.date(2026, 4, 10),
                             lines=h.balanced_lines(led, *_LED))
        original_id = h.post(s, draft.id).id
        s.commit()

    gate = threading.Barrier(2)
    finished = threading.Event()

    def _run(position):
        after = finished if first not in (None, position) else None
        try:
            with factory() as s:
                s.begin()
                set_rls_context(s, org_id, company_id)
                kwargs = h.posting_kwargs(s)
                kwargs["voucher_repo"] = _GatedVoucherRepo(s, gate, after)
                try:
                    actions[position](corrections.PostingPorts(**kwargs),
                                      original_id)
                except corrections.CorrectionError as exc:
                    s.rollback()
                    return exc
                s.commit()
                return None
        finally:
            if first == position:
                finished.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_run, range(2)))

    # one applied (None), the other refused — never both, never a DB error
    winners = [i for i, r in enumerate(results) if r is None]
    assert len(winners) == 1, results
    if first is not None:
        assert winners == [first]

    with factory() as s:
        s.begin()
        set_rls_context(s, org_id, company_id)
        # the original + one contra: the loser left no voucher and no journal
        assert s.execute(text("SELECT count(*) FROM vouchers")).scalar() == 2
        assert s.execute(
            text("SELECT count(*) FROM ledger_entries")).scalar() == 4
        vrepo = repo.SqlVoucherRepo(s)
        original = vrepo.get(original_id)
        if actions[winners[0]] is _reverse:
            assert original.status == "posted"
            assert original.cancelled_by_voucher_id is None
            contra = vrepo.get(original.reversal_voucher_id)
        else:
            assert original.status == "cancelled"
            assert original.reversal_voucher_id is None
            contra = vrepo.get(original.cancelled_by_voucher_id)
        assert contra.status == "posted" and contra.number == "J0002"
        # ...and burned no number
        assert s.execute(text(
            "SELECT last_number FROM voucher_number_sequences")).scalar() == 2
    engine.dispose()
