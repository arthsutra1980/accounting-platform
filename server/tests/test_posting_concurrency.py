"""C2.2: concurrent posts of one series are consecutive + gapless (real txns).

Unlike the rest of the C2 suite (which runs inside a single rolled-back
transaction), gaplessness-under-concurrency can only be shown with **real,
committing, concurrent transactions**. This module spins up a throwaway database
of its own, seeds a company, and posts two drafts of the same series from two
threads that are released together. The ``SELECT … FOR UPDATE`` on the series
counter must serialise them, yielding two distinct, consecutive numbers with no
gap and no duplicate — even though both threads race to create the series row on
first use. Skips when ``TEST_DATABASE_URL`` is unset.
"""
from __future__ import annotations

import datetime as dt
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import (make_engine, make_session_factory,
                                         normalize_database_url, set_rls_context)
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput
from app.services import masters_seed, posting, vouchers

_SERVER_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
_DATE = dt.date(2026, 4, 10)


def _alembic_upgrade(url: str) -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(_SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def fresh_db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_c2_concurrency_test"
    admin = create_engine(base.set(database="postgres"),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    url = base.set(database=db_name).render_as_string(hide_password=False)
    _alembic_upgrade(url)
    yield url
    with admin.connect() as conn:
        conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"), {"d": db_name})
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    admin.dispose()


def test_concurrent_posts_are_consecutive_and_gapless(fresh_db_url):
    engine = make_engine(fresh_db_url)
    factory = make_session_factory(engine)

    # --- seed a company + FY + two drafts of the same (Journal) series ---------
    with factory() as s:
        s.begin()
        org = repo.SqlOrgRepo(s).create(name="Concurrency Firm")
        company = repo.SqlCompanyRepo(s).create(org.id, {"name": "Co", "gstin": ""})
        org_id, company_id = org.id, company.id
        set_rls_context(s, org_id, company_id)
        masters_seed.seed_company_masters(
            org_id=org_id, company_id=company_id,
            groups=repo.SqlAccountGroupRepo(s), ledgers=repo.SqlLedgerRepo(s),
            voucher_types=repo.SqlVoucherTypeRepo(s))
        fy = repo.SqlFinancialYearRepo(s).create(
            org_id=org_id, company_id=company_id, start_date=dt.date(2026, 4, 1),
            end_date=dt.date(2027, 3, 31), label="2026-27")
        jrnl = repo.SqlVoucherTypeRepo(s).find_by_code(company_id, "JOURNAL")
        ledgers = repo.SqlLedgerRepo(s)
        dr = ledgers.find_by_code(company_id, coa.CODE_SUNDRY_DEBTORS).id
        cr = ledgers.find_by_code(company_id, coa.CODE_OUTPUT_CGST).id
        lines = [DraftLineInput(ledger_id=dr, debit=Decimal("100.00")),
                 DraftLineInput(ledger_id=cr, credit=Decimal("100.00"))]
        draft_ids = [
            vouchers.create_draft(
                repo.SqlVoucherRepo(s), org_id=org_id, company_id=company_id,
                fy_id=fy.id, voucher_type_id=jrnl.id, date=_DATE,
                lines=list(lines)).id
            for _ in range(2)]
        s.commit()

    # --- post both drafts from two threads, released together ------------------
    barrier = threading.Barrier(2)

    def _post(draft_id):
        s = factory()
        s.begin()
        set_rls_context(s, org_id, company_id)
        barrier.wait()                       # maximise contention on the counter
        try:
            result = posting.post_voucher(
                voucher_id=draft_id,
                voucher_repo=repo.SqlVoucherRepo(s),
                numbering_repo=repo.SqlNumberingRepo(s),
                entry_repo=repo.SqlLedgerEntryRepo(s),
                voucher_type_repo=repo.SqlVoucherTypeRepo(s),
                ledger_repo=repo.SqlLedgerRepo(s),
                financial_year_repo=repo.SqlFinancialYearRepo(s),
                period_repo=repo.SqlFinancialPeriodRepo(s))
            s.commit()
            return result.number
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        numbers = sorted(pool.map(_post, draft_ids))

    # distinct, consecutive, gapless — exactly J0001 and J0002
    assert numbers == ["J0001", "J0002"], numbers

    # and the journal is whole: exactly 2 lines per voucher, 4 in all
    with factory() as s:
        s.begin()
        set_rls_context(s, org_id, company_id)
        total = s.execute(text("SELECT count(*) FROM ledger_entries")).scalar()
        assert total == 4
        # both series numbers landed on distinct vouchers (no duplicate number)
        posted = s.execute(text(
            "SELECT number FROM vouchers WHERE status='posted' "
            "ORDER BY number")).scalars().all()
        assert posted == ["J0001", "J0002"]
    engine.dispose()
