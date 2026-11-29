"""Plan 0005 D3.0 — the one-reversal-per-voucher index migration."""
from __future__ import annotations

from sqlalchemy import create_engine, text

from test_vouchers_migration import (_alembic_cfg, _rls_forced,  # noqa: F401
                                     throwaway_db_url)

_BEFORE = "b7d41c9a2e58"
_D30 = "c3a1f5d80b27"
_INDEX = "uq_vouchers_reverses_voucher_id"


def _index_def(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT indexdef FROM pg_indexes "
                              "WHERE indexname = :n"), {"n": _INDEX}).scalar()


def test_partial_unique_index_up_down_up(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    for _ in range(2):
        command.upgrade(cfg, _D30)
        definition = _index_def(engine)
        assert definition.startswith("CREATE UNIQUE INDEX")
        assert "WHERE (reverses_voucher_id IS NOT NULL)" in definition
        assert _rls_forced(engine, "vouchers")
        command.downgrade(cfg, _BEFORE)
        assert _index_def(engine) is None
    engine.dispose()
