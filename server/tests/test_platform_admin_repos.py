"""Plan 0023 BE-A1 — the AC1 migration (up/down/up, no model drift) and the
suspension / platform-audit repository methods."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.adapters.persistence import repositories as repo
from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "e5a9c3d7b1f2"
_COLS = [("users", c) for c in ("is_platform_admin", "suspended_at",
                                "suspended_by", "suspension_reason")] + [
    ("organizations", c) for c in ("status", "suspended_at", "suspended_by",
                                   "suspension_reason")]


def _present(conn) -> list:
    found = [(t, c) for t, c in _COLS if conn.execute(text(
        "SELECT count(*) FROM information_schema.columns WHERE table_name = "
        ":t AND column_name = :c"), {"t": t, "c": c}).scalar()]
    if conn.execute(text("SELECT to_regclass('platform_audit_logs')")).scalar():
        found.append("platform_audit_logs")
    return found


def test_migration_up_down_up(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        c.execute(text("INSERT INTO users (email, status) VALUES "
                       "('s@x.com', 'suspended')"))
    command.downgrade(cfg, _REV_BEFORE)
    with engine.connect() as c:
        assert _present(c) == []
        # the older code must still refuse them
        assert c.execute(text("SELECT status FROM users")).scalar() == "disabled"
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    with engine.connect() as c:
        assert len(_present(c)) == len(_COLS) + 1
        assert c.execute(text(
            "SELECT relrowsecurity FROM pg_class WHERE relname = "
            "'platform_audit_logs'")).scalar() is False
    engine.dispose()


def test_suspend_and_reactivate_user_and_org(db):
    users, orgs = repo.SqlUserRepo(db), repo.SqlOrgRepo(db)
    admin = users.create(email="a@x.com")
    u = users.create(email="u@x.com")
    org = orgs.create(name="O")
    assert (u.is_platform_admin, org.status) == (False, "active")

    s = users.suspend(u.id, by=admin.id, reason="fraud report")
    assert (s.status, s.suspended_by, s.suspension_reason) == (
        "suspended", admin.id, "fraud report")
    assert s.suspended_at is not None
    r = users.reactivate(u.id, status="active")
    assert (r.status, r.suspended_at, r.suspended_by,
            r.suspension_reason) == ("active", None, None, None)

    so = orgs.suspend(org.id, by=admin.id, reason="unpaid")
    assert (so.status, so.suspension_reason) == ("suspended", "unpaid")
    assert so.suspended_at is not None
    ro = orgs.reactivate(org.id)
    assert (ro.status, ro.suspended_at, ro.suspension_reason) == (
        "active", None, None)

    users.set_platform_admin(admin.id, True)
    assert [a.id for a in users.list_platform_admins(for_update=True)] == [
        admin.id]


def test_org_status_is_checked(db):
    org = repo.SqlOrgRepo(db).create(name="O")
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE organizations SET status = 'gone' "
                        "WHERE id = :i"), {"i": org.id})


def test_platform_audit_record_and_list(db):
    log = repo.SqlPlatformAuditRepo(db)
    one, two = uuid.uuid4(), uuid.uuid4()
    log.record(actor_user_id=None, actor_label="cli", action="admin.grant",
               target_type="user", target_id=one,
               after={"is_platform_admin": True})
    log.record(actor_user_id=None, actor_label="cli", action="org.suspend",
               target_type="org", target_id=two, reason="unpaid")

    items, total = log.list()
    assert total == 2 and {i.action for i in items} == {"admin.grant",
                                                        "org.suspend"}
    items, total = log.list(target_type="org", target_id=two)
    assert total == 1 and items[0].reason == "unpaid"
    assert log.list(action="admin.grant")[0][0].after_json == {
        "is_platform_admin": True}
    items, total = log.list(limit=1, offset=1)
    assert len(items) == 1 and total == 2
    assert not hasattr(log, "delete") and not hasattr(log, "update")
