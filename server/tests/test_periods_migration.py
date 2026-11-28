"""C3.1: the financial_periods / period_id-FK migration is up/down clean (PG).

Proves the C3 migration round-trips on a **throwaway database of its own** (so it
never disturbs the session-scoped schema the rest of the suite shares): the
``financial_periods`` table comes up RLS ENABLE+FORCE, the ``ledger_entries``
period_id FK is wired, and both drop cleanly on downgrade (C1/C2 tables remain).
Skips when ``TEST_DATABASE_URL`` is unset.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.adapters.persistence.db import normalize_database_url

_SERVER_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

# The revision immediately before C3 (ledger_entries immutable journal, C2).
_REV_BEFORE_C3 = "230ced20a682"


def _alembic_cfg(url: str):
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
    db_name = "ledgerflow_c3_migration_test"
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


def _tables_present(engine) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'")).scalars().all()
    return set(rows)


def _rls_forced(engine, table: str) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname = :t"), {"t": table}).scalar())


def _period_fk_present(engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text(
            "SELECT count(*) FROM information_schema.table_constraints "
            "WHERE constraint_name = "
            "'fk_ledger_entries_period_id_financial_periods' "
            "AND table_name = 'ledger_entries'")).scalar())


def test_c3_migration_up_down_roundtrip(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)

    # up to head → table exists, RLS-forced, ledger_entries period FK wired
    command.upgrade(cfg, "head")
    assert "financial_periods" in _tables_present(engine)
    assert _rls_forced(engine, "financial_periods"), \
        "financial_periods must be RLS ENABLE+FORCE"
    assert _period_fk_present(engine), "ledger_entries.period_id FK must exist"

    # down one → financial_periods + the FK gone, C1/C2 tables remain
    command.downgrade(cfg, _REV_BEFORE_C3)
    present = _tables_present(engine)
    assert "financial_periods" not in present, \
        "financial_periods must drop on downgrade"
    assert not _period_fk_present(engine), "the period FK must drop on downgrade"
    assert "ledger_entries" in present and "vouchers" in present

    # up again → clean (no leftover objects blocking re-create)
    command.upgrade(cfg, "head")
    assert "financial_periods" in _tables_present(engine)
    engine.dispose()
