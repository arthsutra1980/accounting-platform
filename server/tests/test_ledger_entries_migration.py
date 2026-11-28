"""C2.1: the ledger_entries Alembic migration is up/down clean (Postgres).

Proves the C2 migration round-trips on a **throwaway database of its own** (so it
never disturbs the session-scoped schema the rest of the suite shares), that the
table comes up RLS ENABLE+FORCE, that the immutability trigger (C2.5) is present,
and that the migration + its trigger/policy drop cleanly on downgrade. Skips when
``TEST_DATABASE_URL`` is unset.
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

# The revision immediately before C2 (vouchers + draft lines).
_REV_BEFORE_C2 = "a2f8e40e2ba3"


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
    db_name = "ledgerflow_c2_migration_test"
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


def _trigger_present(engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text(
            "SELECT count(*) FROM pg_trigger "
            "WHERE tgname = 'trg_ledger_entries_immutable'")).scalar())


def test_c2_migration_up_down_roundtrip(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)

    # up to head → table exists, RLS-forced, immutability trigger present
    command.upgrade(cfg, "head")
    assert "ledger_entries" in _tables_present(engine)
    assert _rls_forced(engine, "ledger_entries"), "ledger_entries must be RLS ENABLE+FORCE"
    assert _trigger_present(engine), "immutability trigger must exist (C2.5)"

    # down one → ledger_entries + its trigger/function gone, C1 tables remain
    command.downgrade(cfg, _REV_BEFORE_C2)
    present = _tables_present(engine)
    assert "ledger_entries" not in present, "ledger_entries must drop on downgrade"
    assert not _trigger_present(engine), "trigger must drop with the table"
    with engine.connect() as conn:
        fn = conn.execute(text(
            "SELECT count(*) FROM pg_proc WHERE proname = "
            "'ledger_entries_immutable'")).scalar()
    assert fn == 0, "immutability function must drop on downgrade"
    assert "vouchers" in present and "voucher_lines" in present

    # up again → clean (no leftover objects blocking re-create)
    command.upgrade(cfg, "head")
    assert "ledger_entries" in _tables_present(engine)
    engine.dispose()
