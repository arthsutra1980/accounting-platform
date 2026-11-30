"""C1.1: the vouchers + draft-lines Alembic migration is up/down clean (Postgres).

Proves the C1 migration round-trips without error and that the two new
tenant-data tables + their RLS come and go together, on a **throwaway database of
its own** (so it never disturbs the session-scoped schema the rest of the suite
shares). Skips when ``TEST_DATABASE_URL`` is unset.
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

# The revision immediately before C1 (masters-lite schema + its RLS).
_REV_BEFORE_C1 = "0be3e82da013"
_C1_TABLES = ("vouchers", "voucher_lines")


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
    db_name = "ledgerflow_c1_migration_test"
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


def test_c1_migration_up_down_roundtrip(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)

    # up to head → both tables exist, each RLS-forced
    command.upgrade(cfg, "head")
    present = _tables_present(engine)
    assert set(_C1_TABLES) <= present
    for t in _C1_TABLES:
        assert _rls_forced(engine, t), f"{t} must be RLS ENABLE+FORCE"

    # down one → the C1 tables are gone, the C0 masters-lite tables remain
    command.downgrade(cfg, _REV_BEFORE_C1)
    present = _tables_present(engine)
    assert not (set(_C1_TABLES) & present), "C1 tables must drop on downgrade"
    assert "financial_years" in present and "ledgers" in present

    # up again → clean (no leftover objects blocking re-create)
    command.upgrade(cfg, "head")
    assert set(_C1_TABLES) <= _tables_present(engine)
    engine.dispose()
