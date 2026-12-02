"""Plan 0012b BE1 — stock_item_mappings: migration, RLS, constraints, upsert,
cascades, and the stock:write permission table.
"""
from __future__ import annotations

import os
import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.services import authz, stock_items as si

from _c3_helpers import seed_masters, two_companies
from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "e8b4d2f6a1c3"
_REV = "b7c4e9a2d6f1"


def test_migration_up_down_up_single_head(throwaway_db_url):  # noqa: F811
    from alembic import command
    from alembic.script import ScriptDirectory
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        assert c.execute(text(
            "SELECT to_regclass('stock_item_mappings')")).scalar() is None
        assert c.execute(text(
            "SELECT count(*) FROM pg_constraint WHERE conname = "
            "'uq_parties_company_id_id'")).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    with engine.connect() as c:
        forced, enabled = c.execute(text(
            "SELECT relforcerowsecurity, relrowsecurity FROM pg_class "
            "WHERE relname = 'stock_item_mappings'")).one()
        assert forced and enabled
    engine.dispose()


def _item(db, org, co, name):
    return repo.SqlStockRepo(db).create_item(
        org_id=org, company_id=co, name=name, unit="NOS", hsn_sac=None,
        gst_rate=Decimal("18"), reorder_level=None, created_by=None)


def _party(db, org, co, name):
    return repo.SqlPartyRepo(db).create(org_id=org, company_id=co, name=name)


def _setup(db, set_tenant):
    org, a, b = two_companies(db)
    out = {}
    for tag, co in (("a", a), ("b", b)):
        set_tenant(org, co)
        seed_masters(db, org, co)
        out[tag] = {"item": _item(db, org, co, f"Item {tag}"),
                    "party": _party(db, org, co, f"Party {tag}")}
    return org, a, b, out


def _upsert(db, org, co, key, item_id, party_id=None):
    return repo.SqlStockMappingRepo(db).upsert(
        org_id=org, company_id=co, party_id=party_id, description_key=key,
        stock_item_id=item_id, source_document_id=None, actor_user_id=None)


def test_rls_and_cross_company_references(db, set_tenant):
    org, a, b, d = _setup(db, set_tenant)
    set_tenant(org, a)
    _upsert(db, org, a, "angle", d["a"]["item"].id)
    set_tenant(org, b)
    repo_b = repo.SqlStockMappingRepo(db)
    db.expire_all()
    assert repo_b.list_for_company(a) == []      # RLS hides A's rows
    # INSERT into A's tenant while scoped to B fails the policy
    with pytest.raises(DBAPIError) as exc:
        with db.begin_nested():
            db.execute(text(
                "INSERT INTO stock_item_mappings (org_id, company_id, "
                "description_key) VALUES (:o, :c, 'x')"), {"o": org, "c": a})
    assert "row-level security" in str(exc.value)
    # cross-company item / party → composite FK fails
    for col, val in (("stock_item_id", d["a"]["item"].id),
                     ("party_id", d["a"]["party"].id)):
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.execute(text(
                    f"INSERT INTO stock_item_mappings (org_id, company_id, "
                    f"description_key, {col}) VALUES (:o, :c, 'y', :v)"),
                    {"o": org, "c": b, "v": val})
    # UPDATE of A's row from B's scope touches nothing
    n = db.execute(text("UPDATE stock_item_mappings SET description_key='z'")
                   ).rowcount
    assert n == 0


def test_key_check_and_partial_uniques(db, set_tenant):
    org, a, _b, d = _setup(db, set_tenant)
    set_tenant(org, a)
    item, party = d["a"]["item"], d["a"]["party"]
    for bad in ("", "k" * 121):
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.execute(text(
                    "INSERT INTO stock_item_mappings (org_id, company_id, "
                    "description_key) VALUES (:o, :c, :k)"),
                    {"o": org, "c": a, "k": bad})
    _upsert(db, org, a, "angle", item.id)
    _upsert(db, org, a, "angle", item.id, party.id)   # same key, other scope ok
    assert len(repo.SqlStockMappingRepo(db).list_for_company(a)) == 2
    for pid in (None, party.id):                       # raw dup per scope fails
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.execute(text(
                    "INSERT INTO stock_item_mappings (org_id, company_id, "
                    "party_id, description_key) VALUES (:o, :c, :p, 'angle')"),
                    {"o": org, "c": a, "p": pid})


def test_upsert_before_changed_and_noop(db, set_tenant):
    org, a, _b, d = _setup(db, set_tenant)
    set_tenant(org, a)
    item = d["a"]["item"]
    other = _item(db, org, a, "Other")
    r1 = _upsert(db, org, a, "angle", item.id)
    assert r1.before is None and r1.changed and r1.mapping.stock_item_id == item.id
    r2 = _upsert(db, org, a, "angle", item.id)               # same target
    assert not r2.changed and r2.before.id == r1.mapping.id
    r3 = _upsert(db, org, a, "angle", other.id)              # change
    assert r3.changed and r3.before.stock_item_id == item.id
    assert r3.mapping.id == r1.mapping.id and r3.mapping.stock_item_id == other.id
    r4 = _upsert(db, org, a, "angle", None)                  # → not stock
    assert r4.changed and r4.mapping.stock_item_id is None
    assert len(repo.SqlStockMappingRepo(db).list_for_company(a)) == 1


def test_item_delete_cascades_mappings_with_one_audit(db, set_tenant):
    org, a, _b, d = _setup(db, set_tenant)
    set_tenant(org, a)
    item = d["a"]["item"]
    _upsert(db, org, a, "angle", item.id)
    _upsert(db, org, a, "angle", item.id, d["a"]["party"].id)
    _upsert(db, org, a, "freight", None)                     # not stock: stays
    mrepo, audit = repo.SqlStockMappingRepo(db), repo.SqlAuditLogRepo(db)
    si.delete_item(stock_repo=repo.SqlStockRepo(db), company_id=a,
                   item_id=item.id, actor_user_id=None, audit_repo=audit,
                   mapping_repo=mrepo)
    db.expire_all()
    assert [x.description_key for x in mrepo.list_for_company(a)] == ["freight"]
    rows = audit.list_for_company(a, entity_type="stock_item")
    assert len(rows) == 1 and len(rows[0].before_json["mappings"]) == 2


def test_party_delete_cascades_party_mappings(db, set_tenant):
    org, a, _b, d = _setup(db, set_tenant)
    set_tenant(org, a)
    _upsert(db, org, a, "angle", d["a"]["item"].id, d["a"]["party"].id)
    db.execute(text("DELETE FROM parties WHERE id = :p"),
               {"p": d["a"]["party"].id})
    db.expire_all()
    assert repo.SqlStockMappingRepo(db).list_for_company(a) == []


def test_concurrent_upserts_leave_one_row(engine):
    """Two real transactions race on one key → exactly one row."""
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Race Firm")
        co = repo.SqlCompanyRepo(s).create(org.id, {"name": "Race Co",
                                                    "gstin": ""})
        org_id, co_id = org.id, co.id
        set_rls_context(s, org_id, co_id)
        seed_masters(s, org_id, co_id)
        i1 = _item(s, org_id, co_id, "One").id
        i2 = _item(s, org_id, co_id, "Two").id
    errors, barrier = [], threading.Barrier(2)

    def work(item_id):
        try:
            with Session(engine) as s, s.begin():
                set_rls_context(s, org_id, co_id)
                barrier.wait(timeout=10)
                _upsert(s, org_id, co_id, "angle", item_id)
        except Exception as exc:                        # pragma: no cover
            errors.append(exc)

    ts = [threading.Thread(target=work, args=(i,)) for i in (i1, i2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    try:
        assert not errors, errors
        with Session(engine) as s, s.begin():
            set_rls_context(s, org_id, co_id)
            assert len(repo.SqlStockMappingRepo(s).list_for_company(co_id)) == 1
    finally:
        with engine.begin() as c:
            c.execute(text("SELECT set_config('app.current_org_id', :o, true)"),
                      {"o": str(org_id)})
            c.execute(text("DELETE FROM organizations WHERE id = :o"),
                      {"o": org_id})


# --- permissions --------------------------------------------------------------
_ROLES = ("platform_admin", "org_admin", "ca_professional", "accountant",
          "business_owner", "finance_manager", "data_entry_operator", "auditor")


def test_stock_write_role_table():
    stock_write = {"platform_admin", "org_admin", "ca_professional",
                   "accountant", "business_owner", "finance_manager",
                   "data_entry_operator"}
    masters_write = stock_write - {"data_entry_operator"}
    assert set(authz.ROLE_PERMISSIONS) == set(_ROLES)
    for role in _ROLES:
        perms = authz.ROLE_PERMISSIONS[role]
        assert (authz.STOCK_WRITE in perms) == (role in stock_write), role
        assert (authz.MASTERS_WRITE in perms) == (role in masters_write), role
        # stock:write is exactly "data entry + every masters:write role"
        assert (authz.STOCK_WRITE in perms) == (
            authz.MASTERS_WRITE in perms or role == "data_entry_operator")
