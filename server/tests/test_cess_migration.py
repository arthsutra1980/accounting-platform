"""Plan 0018 E3 — the cess-rate migration: up/down/up with one head and no
model drift, NULL defaults (no backfill) and the 0–400 CHECK. Alembic runs
only against the throwaway local test DB."""
from __future__ import annotations

from sqlalchemy import create_engine, text

from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "c3e7a1f9d2b4"
_REV = "d8f2b6c4a9e1"
_TABLES = ("stock_items", "stock_groups", "voucher_item_lines")


def _has(conn, table):
    return conn.execute(text(
        "SELECT count(*) FROM information_schema.columns WHERE table_name = "
        ":t AND column_name = 'cess_rate'"), {"t": table}).scalar() == 1


def test_migration_up_down_up_single_head(throwaway_db_url):  # noqa: F811
    from alembic import command
    from alembic.script import ScriptDirectory
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        assert not any(_has(c, t) for t in _TABLES)
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1                  # later plans chain on top
    assert _REV in {r.revision for r in ScriptDirectory.from_config(
        cfg).walk_revisions("base", heads[0])}
    with engine.connect() as c:
        assert all(_has(c, t) for t in _TABLES)
        checks = {r[0] for r in c.execute(text(
            "SELECT conname FROM pg_constraint WHERE conname LIKE "
            "'ck_stock_%_cess_rate'"))}
        assert checks == {"ck_stock_items_cess_rate",
                          "ck_stock_groups_cess_rate"}
    engine.dispose()
