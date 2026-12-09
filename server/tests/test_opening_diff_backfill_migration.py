"""Plan 0010 BE2: the Opening Balance Difference backfill data migration.

On a throwaway database: a company that existed before the migration (has a
``Capital Account`` group) gains exactly one OPENING_DIFF ledger; a company
without it is untouched; down/up/up is clean and idempotent; RLS stays forced.
Skips without ``TEST_DATABASE_URL``.
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url, set_rls_context
from test_cash_bank_backfill_migration import _cfg

from _schema_shims import add_company_c1, drop_company_c1

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
_REV_BEFORE = "d4e8b1c7a920"
_REV = "f1a6c3d8e297"
_REV_CAPITAL = "a2d7e4b9c013"


@pytest.fixture()
def throwaway_db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_opening_diff_backfill_test"
    admin = create_engine(base.set(database="postgres"),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    yield base.set(database=db_name).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"), {"d": db_name})
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    admin.dispose()


def _count(engine, org_id, company_id):
    with Session(engine) as s, s.begin():
        set_rls_context(s, org_id, company_id)
        return s.execute(text(
            "SELECT count(*), bool_and(l.is_system AND g.name = 'Capital Account' "
            "AND l.name = 'Opening Balance Difference') FROM ledgers l "
            "JOIN account_groups g ON g.id = l.account_group_id "
            "WHERE l.code = 'OPENING_DIFF'")).one()


def test_backfill_adds_opening_diff_idempotently(throwaway_db_url):
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)

    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Old Firm")
        old = repo.SqlCompanyRepo(s).create(org.id, {"name": "Old Co", "gstin": ""})
        bare = repo.SqlCompanyRepo(s).create(org.id, {"name": "Bare Co", "gstin": ""})
        set_rls_context(s, org.id, old.id)
        repo.SqlAccountGroupRepo(s).create(
            org_id=org.id, company_id=old.id, name="Capital Account",
            nature="equity", is_system=True)
        org_id, old_id, bare_id = org.id, old.id, bare.id

    assert _count(engine, org_id, old_id)[0] == 0
    command.upgrade(cfg, _REV)
    assert tuple(_count(engine, org_id, old_id)) == (1, True)
    assert _count(engine, org_id, bare_id)[0] == 0

    command.downgrade(cfg, _REV_BEFORE)
    assert _count(engine, org_id, old_id)[0] == 0
    command.upgrade(cfg, _REV)
    drop_company_c1(engine)
    command.upgrade(cfg, "head")
    assert tuple(_count(engine, org_id, old_id)) == (1, True)

    with engine.connect() as conn:
        for t in ("account_groups", "ledgers", "voucher_lines", "ledger_entries"):
            assert conn.execute(text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname = :t"), {"t": t}).scalar(), t
    engine.dispose()


def test_backfill_adds_capital_idempotently(throwaway_db_url):
    """Plan 0010 BE10: same pattern for the system Capital ledger; a company
    that already has a ledger named "Capital" keeps it (no clash)."""
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, _REV)
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)

    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Old Firm")
        old = repo.SqlCompanyRepo(s).create(org.id, {"name": "Old Co", "gstin": ""})
        own = repo.SqlCompanyRepo(s).create(org.id, {"name": "Own Co", "gstin": ""})
        for co in (old, own):
            set_rls_context(s, org.id, co.id)
            g = repo.SqlAccountGroupRepo(s).create(
                org_id=org.id, company_id=co.id, name="Capital Account",
                nature="equity", is_system=True)
            if co is own:
                repo.SqlLedgerRepo(s).create(
                    org_id=org.id, company_id=co.id, account_group_id=g.id,
                    name="Capital", is_system=False)
        org_id, old_id, own_id = org.id, old.id, own.id

    def count(cid, system_only=True):
        with Session(engine) as s, s.begin():
            set_rls_context(s, org_id, cid)
            return s.execute(text(
                "SELECT count(*) FROM ledgers WHERE name = 'Capital'"
                + (" AND code = 'CAPITAL' AND is_system" if system_only else ""))
            ).scalar()

    command.upgrade(cfg, _REV_CAPITAL)
    assert count(old_id) == 1
    assert (count(own_id), count(own_id, False)) == (0, 1)
    command.downgrade(cfg, _REV)
    assert count(old_id) == 0 and count(own_id, False) == 1
    command.upgrade(cfg, _REV_CAPITAL)
    assert count(old_id) == 1
    with engine.connect() as conn:
        for t in ("account_groups", "ledgers", "voucher_lines", "ledger_entries"):
            assert conn.execute(text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname = :t"), {"t": t}).scalar(), t
    engine.dispose()
