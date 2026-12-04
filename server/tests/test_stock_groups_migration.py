"""Plan 0015 B2 — stock_groups: migration, RLS, constraints and the repository."""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.adapters.persistence import repositories as repo
from app.ports.stock_group_repo import DuplicateStockGroupName, StockGroupInUse

from _c3_helpers import seed_masters, two_companies
from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "b7c4e9a2d6f1"
_REV = "d2a6f8c4b1e7"


def test_migration_up_down_up(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.begin() as c:                  # an item that predates groups
        org = c.execute(text("INSERT INTO organizations (name) VALUES ('O') "
                             "RETURNING id")).scalar_one()
        co = c.execute(text("INSERT INTO companies (org_id, name) "
                            "VALUES (:o, 'C') RETURNING id"),
                       {"o": org}).scalar_one()
        c.execute(text("SELECT set_config('app.current_org_id', :o, true), "
                       "set_config('app.current_company_id', :c, true)"),
                  {"o": str(org), "c": str(co)})
        c.execute(text("INSERT INTO stock_items (org_id, company_id, name, "
                       "gst_rate) VALUES (:o, :c, 'Rod', 18)"),
                  {"o": org, "c": co})
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    with engine.connect() as c:
        assert c.execute(text(
            "SELECT to_regclass('stock_groups')")).scalar() is None
        assert c.execute(text(
            "SELECT count(*) FROM information_schema.columns WHERE "
            "table_name = 'stock_items' AND column_name = 'group_id'")
        ).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                         # models == schema
    with engine.connect() as c:
        forced, enabled = c.execute(text(
            "SELECT relforcerowsecurity, relrowsecurity FROM pg_class "
            "WHERE relname = 'stock_groups'")).one()
        assert forced and enabled
    engine.dispose()


def _group(db, org, co, name, parent_id=None):
    return repo.SqlStockGroupRepo(db).create(
        org_id=org, company_id=co, parent_id=parent_id, name=name,
        hsn_sac="7216", gst_rate=Decimal("18"), created_by=None)


def _item(db, org, co, name, group_id=None):
    return repo.SqlStockRepo(db).create_item(
        org_id=org, company_id=co, name=name, unit="NOS", hsn_sac=None,
        gst_rate=Decimal("18"), reorder_level=None, created_by=None,
        group_id=group_id)


def _setup(db, set_tenant):
    org, a, b = two_companies(db)
    set_tenant(org, a)
    seed_masters(db, org, a)
    group = _group(db, org, a, "Steel")
    set_tenant(org, b)
    seed_masters(db, org, b)
    return org, a, b, group


def test_company_b_cannot_read_or_reference_company_as_group(db, set_tenant):
    org, a, b, group = _setup(db, set_tenant)
    db.expunge_all()
    groups = repo.SqlStockGroupRepo(db)
    assert groups.get(group.id) is None and groups.list_for_company(a) == []
    # neither a sub-group nor an item of B can point at A's group
    for make in (lambda: _group(db, org, b, "Sub", parent_id=group.id),
                 lambda: _item(db, org, b, "Rod", group_id=group.id)):
        with pytest.raises(IntegrityError) as exc:
            with db.begin_nested():
                make()
        assert "fk_stock_" in str(exc.value)
    with pytest.raises(DBAPIError) as exc:     # nor insert into A's tenant
        with db.begin_nested():
            _group(db, org, a, "Planted")
    assert "row-level security" in str(exc.value)


def test_names_references_and_counts(db, set_tenant):
    org, a, _b, steel = _setup(db, set_tenant)
    set_tenant(org, a)
    groups = repo.SqlStockGroupRepo(db)
    groups.lock_company(a)
    with pytest.raises(DuplicateStockGroupName):
        _group(db, org, a, "STEEL")
    angles = _group(db, org, a, "angles", parent_id=steel.id)
    with pytest.raises(DuplicateStockGroupName):
        groups.update(angles.id, {"name": "steel"})
    assert [g.name for g in groups.list_for_company(a)] == ["angles", "Steel"]
    item = _item(db, org, a, "L 50", group_id=angles.id)
    assert item.group_id == angles.id
    assert groups.item_counts(a) == {angles.id: 1}
    for gid in (steel.id, angles.id):           # has a sub-group / an item
        with pytest.raises(StockGroupInUse):
            groups.delete(gid)
    repo.SqlStockRepo(db).update_item(item.id, {"group_id": None})
    groups.delete(angles.id)
    groups.delete(steel.id)
    assert groups.list_for_company(a) == []
    with pytest.raises(IntegrityError):         # negative rate
        with db.begin_nested():
            db.execute(text(
                "INSERT INTO stock_groups (org_id, company_id, name, gst_rate)"
                " VALUES (:o, :c, 'neg', -1)"), {"o": org, "c": a})
