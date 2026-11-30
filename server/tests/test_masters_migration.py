"""C0.1: the masters-lite Alembic migration is up/down clean (on Postgres).

Proves the migration round-trips without error and that the six new tenant-data
tables + their RLS come and go together. Runs on a **throwaway database of its
own** (created/dropped here) so it never disturbs the session-scoped schema the
rest of the suite shares. Skips when ``TEST_DATABASE_URL`` is unset.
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

# The revision immediately before C0 (identity schema + its RLS).
_REV_BEFORE_C0 = "7cb786f15c16"
_C0_TABLES = ("financial_years", "account_groups", "parties", "ledgers",
              "voucher_types", "voucher_number_sequences")


def _alembic_cfg(url: str):
    from alembic.config import Config
    cfg = Config(str(_SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture()
def throwaway_db_url():
    """A fresh empty database, dropped on teardown."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_c0_migration_test"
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


def test_c0_migration_up_down_roundtrip(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)

    # up to head → all six tables exist, every one RLS-forced
    command.upgrade(cfg, "head")
    present = _tables_present(engine)
    assert set(_C0_TABLES) <= present
    for t in _C0_TABLES:
        assert _rls_forced(engine, t), f"{t} must be RLS ENABLE+FORCE"

    # down one → the six C0 tables are gone, identity plane remains
    command.downgrade(cfg, _REV_BEFORE_C0)
    present = _tables_present(engine)
    assert not (set(_C0_TABLES) & present), "C0 tables must drop on downgrade"
    assert "companies" in present and "documents" in present

    # up again → clean (no leftover objects blocking re-create)
    command.upgrade(cfg, "head")
    assert set(_C0_TABLES) <= _tables_present(engine)
    engine.dispose()
