"""Plan 0005 D3.0 — two concurrent reversals of one voucher (real txns).

Both threads are held at a barrier AFTER they have read the original as not yet
reversed, so each run exercises the real race. Exactly one may post a reversal.
Skips when ``TEST_DATABASE_URL`` is unset.
"""
from __future__ import annotations

import datetime as dt
import threading
from concurrent.futures import ThreadPoolExecutor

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
    """Waits for the other thread once the reversal draft exists."""

    def __init__(self, session, gate: threading.Barrier) -> None:
        super().__init__(session)
        self._gate = gate

    def create_draft(self, **kwargs):
        draft = super().create_draft(**kwargs)
        self._gate.wait(timeout=30)
        return draft


def test_concurrent_reversals_post_exactly_one(fresh_db_url):  # noqa: F811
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

    def _reverse(_):
        with factory() as s:
            s.begin()
            set_rls_context(s, org_id, company_id)
            kwargs = h.posting_kwargs(s)
            kwargs["voucher_repo"] = _GatedVoucherRepo(s, gate)
            try:
                reversal = corrections.reverse_voucher(
                    ports=corrections.PostingPorts(**kwargs),
                    voucher_id=original_id, reversal_date=dt.date(2026, 5, 1),
                    reason="race")
            except corrections.CorrectionError as exc:
                s.rollback()
                return exc
            s.commit()
            return reversal

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_reverse, range(2)))

    refused = [r for r in results
               if isinstance(r, corrections.CorrectionError)]
    winners = [r for r in results if r not in refused]
    assert len(refused) == 1 and len(winners) == 1, results
    winner = winners[0]
    assert winner.number == "J0002"

    with factory() as s:
        s.begin()
        set_rls_context(s, org_id, company_id)
        # the original + one reversal: the loser left no voucher and no journal
        assert s.execute(text("SELECT count(*) FROM vouchers")).scalar() == 2
        assert s.execute(
            text("SELECT count(*) FROM ledger_entries")).scalar() == 4
        original = repo.SqlVoucherRepo(s).get(original_id)
        assert original.status == "posted"
        assert original.reversal_voucher_id == winner.id
        # ...and burned no number
        assert s.execute(text(
            "SELECT last_number FROM voucher_number_sequences")).scalar() == 2
    engine.dispose()
