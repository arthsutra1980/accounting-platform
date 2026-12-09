"""Plan 0009 BE2: the Cash/Bank backfill data migration.

On a throwaway database: a company that existed before the migration (has a
``Current Assets`` group but no cash/bank masters) gains exactly 2 groups + 1
ledger on upgrade; a company without ``Current Assets`` is untouched; a
downgrade/upgrade cycle is clean and idempotent. Skips without
``TEST_DATABASE_URL``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url, set_rls_context

from _schema_shims import add_company_c1

_SERVER_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
_REV_BEFORE = "b3f7a9d21c84"
_REV = "d4e8b1c7a920"


def _cfg(url: str):
    from alembic.config import Config
    cfg = Config(str(_SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture()
def throwaway_db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_cash_bank_backfill_test"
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


def _counts(engine, org_id, company_id):
    with Session(engine) as s, s.begin():
        set_rls_context(s, org_id, company_id)
        groups = s.execute(text(
            "SELECT count(*) FROM account_groups WHERE name IN "
            "('Cash-in-Hand', 'Bank Accounts')")).scalar()
        ledgers = s.execute(text(
            "SELECT count(*) FROM ledgers WHERE code = 'CASH'")).scalar()
        parent_ok = s.execute(text(
            "SELECT bool_and(g.parent_id = ca.id AND g.nature = 'asset' "
            "AND g.is_system) FROM account_groups g, account_groups ca "
            "WHERE g.name IN ('Cash-in-Hand', 'Bank Accounts') "
            "AND ca.name = 'Current Assets'")).scalar()
    return groups, ledgers, parent_ok


def test_backfill_adds_cash_bank_idempotently(throwaway_db_url):
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)

    # A pre-existing company with only the old "Current Assets" group, and one
    # without it (never seeded) — both created before the migration runs.
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Old Firm")
        old = repo.SqlCompanyRepo(s).create(org.id, {"name": "Old Co", "gstin": ""})
        bare = repo.SqlCompanyRepo(s).create(org.id, {"name": "Bare Co", "gstin": ""})
        set_rls_context(s, org.id, old.id)
        repo.SqlAccountGroupRepo(s).create(
            org_id=org.id, company_id=old.id, name="Current Assets",
            nature="asset", is_system=True)
        org_id, old_id, bare_id = org.id, old.id, bare.id

    assert _counts(engine, org_id, old_id)[:2] == (0, 0)

    command.upgrade(cfg, _REV)
    assert _counts(engine, org_id, old_id) == (2, 1, True)
    assert _counts(engine, org_id, bare_id)[:2] == (0, 0)

    # down → removed (nothing references them); up again → same rows, no dupes
    command.downgrade(cfg, _REV_BEFORE)
    assert _counts(engine, org_id, old_id)[:2] == (0, 0)
    command.upgrade(cfg, _REV)
    assert _counts(engine, org_id, old_id) == (2, 1, True)

    # RLS is still forced on every table the migration touched
    with engine.connect() as conn:
        for t in ("account_groups", "ledgers", "voucher_lines", "ledger_entries"):
            assert conn.execute(text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname = :t"), {"t": t}).scalar(), t
    engine.dispose()
