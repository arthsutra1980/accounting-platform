"""Plan 0018 E1 — the reverse-charge migration: up/down/up with one head and
no model drift, defaults false (no backfill), and the posted-voucher freeze of
``vouchers.reverse_charge``. Alembic runs only against the throwaway local
test DB."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)
from test_voucher_gst_migration import _setup

_REV_BEFORE = "b7d4e2a9c6f1"
_REV = "c3e7a1f9d2b4"


def _cols(conn, table):
    return {r[0]: (r[1], r[2]) for r in conn.execute(text(
        "SELECT column_name, is_nullable, column_default FROM "
        "information_schema.columns WHERE table_name = :t"), {"t": table})}


def test_migration_up_down_up(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        assert "reverse_charge" not in _cols(c, "vouchers")
        assert "reverse_charge_default" not in _cols(c, "parties")
        assert c.execute(text(
            "SELECT count(*) FROM pg_proc WHERE proname = "
            "'vouchers_reverse_charge_frozen'")).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    with engine.connect() as c:
        nullable, default = _cols(c, "vouchers")["reverse_charge"]
        assert nullable == "NO" and default == "false"
        nullable, default = _cols(c, "parties")["reverse_charge_default"]
        assert nullable == "NO" and default == "false"
        assert c.execute(text(
            "SELECT count(*) FROM pg_trigger WHERE tgname = "
            "'trg_vouchers_reverse_charge_frozen'")).scalar() == 1
    engine.dispose()


def test_reverse_charge_is_frozen_once_posted(db):
    _org, _a, _b, v = _setup(db)
    # draft: editable
    db.execute(text("UPDATE vouchers SET reverse_charge = true WHERE id=:i"),
               {"i": v.id})
    db.execute(text("UPDATE vouchers SET status = 'posted' WHERE id=:i"),
               {"i": v.id})
    with pytest.raises(DBAPIError, match="reverse_charge of a posted voucher"):
        with db.begin_nested():
            db.execute(text("UPDATE vouchers SET reverse_charge = false "
                            "WHERE id=:i"), {"i": v.id})
    # other updates of a posted voucher are not this trigger's business
    db.execute(text("UPDATE vouchers SET narration = 'x' WHERE id=:i"),
               {"i": v.id})
