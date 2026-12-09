"""Plan 0012 BE1 — stock tables, RLS, immutability, Stock-in-Hand seed/backfill.

* migration up → down → up on a throwaway DB; the backfill adds the
  ``Stock-in-Hand`` group + ``STOCK_IN_HAND`` ledger (renamed "Stock-in-Hand
  (items)" when a ledger of that name exists) and running it twice is a no-op;
* RLS isolation on ``stock_items`` / ``voucher_item_lines`` / ``stock_entries``,
  including a row that references another company's item (composite FK fails);
* a raw UPDATE / DELETE on ``stock_entries`` raises (trigger);
* the masters seed lays down the group + ledger for new companies.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import os
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url, set_rls_context
from app.domain import coa
from app.ports.stock_repo import ItemLineInput, StockEntryInput
from app.ports.voucher_repo import DraftLineInput

from _c3_helpers import make_fy, seed_masters, two_companies
from test_cash_bank_backfill_migration import _cfg

from _schema_shims import add_company_c1, drop_company_c1

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
_REV_BEFORE = "c7e3f1a9b2d4"
_REV = "e8b4d2f6a1c3"
_MIG = next((Path(__file__).resolve().parents[1] / "migrations" / "versions")
            .glob(f"*{_REV}*.py"))


def _migration_module():
    spec = importlib.util.spec_from_file_location("stock_mig", _MIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def throwaway_db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_stock_mig_test"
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


def _seed_ledgers(engine, *, with_name_clash):
    """Two companies with a Current Assets group; company A optionally already
    has a user ledger called "Stock-in-Hand"."""
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Stock Firm")
        out = []
        for i, clash in enumerate((with_name_clash, False)):
            co = repo.SqlCompanyRepo(s).create(org.id, {"name": f"Co {i}",
                                                       "gstin": ""})
            set_rls_context(s, org.id, co.id)
            grp = repo.SqlAccountGroupRepo(s).create(
                org_id=org.id, company_id=co.id, name="Current Assets",
                nature="asset", is_system=True)
            if clash:
                repo.SqlLedgerRepo(s).create(
                    org_id=org.id, company_id=co.id, account_group_id=grp.id,
                    name="stock-in-hand")
            out.append((org.id, co.id))
        return out


def _as_owner(engine, sql):
    """Run SQL with FORCE RLS lifted (like the backfill itself does)."""
    with engine.begin() as c:
        for t in ("account_groups", "ledgers"):
            c.execute(text(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"))
        res = [c.execute(text(q)).rowcount for q in sql]
        for t in ("account_groups", "ledgers"):
            c.execute(text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))
    return res


def test_migration_up_down_up_and_backfill_idempotent(throwaway_db_url):
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    try:
        command.upgrade(cfg, _REV_BEFORE)
        add_company_c1(engine)            # the ORM is at head (plan 0018 C1)
        (_, co_a), (_, co_b) = _seed_ledgers(engine, with_name_clash=True)

        command.upgrade(cfg, _REV)
        command.downgrade(cfg, _REV_BEFORE)
        command.upgrade(cfg, _REV)
        drop_company_c1(engine)
        command.upgrade(cfg, "head")
        command.check(cfg)                    # models == schema

        names = {cid: (n, g, pg) for cid, n, g, pg in
                 _as_owner_rows(engine)}
        assert names[co_a] == ("Stock-in-Hand (items)", "Stock-in-Hand",
                               "Current Assets")
        assert names[co_b] == ("Stock-in-Hand", "Stock-in-Hand",
                               "Current Assets")
        # the backfill run again changes nothing
        assert _as_owner(engine, _migration_module().BACKFILL_SQL) == [0, 0]
        assert len(_as_owner_rows(engine)) == 2
        with engine.connect() as c:
            for t in ("stock_items", "voucher_item_lines", "stock_entries"):
                forced, enabled = c.execute(text(
                    "SELECT relforcerowsecurity, relrowsecurity FROM pg_class "
                    "WHERE relname = :t"), {"t": t}).one()
                assert forced and enabled, t
    finally:
        engine.dispose()


def _as_owner_rows(engine):
    with engine.begin() as c:
        for t in ("account_groups", "ledgers"):
            c.execute(text(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"))
        rows = c.execute(text(
            "SELECT l.company_id, l.name, g.name, pg.name FROM ledgers l "
            "JOIN account_groups g ON g.id = l.account_group_id "
            "JOIN account_groups pg ON pg.id = g.parent_id "
            "WHERE l.code = 'STOCK_IN_HAND'")).all()
        for t in ("account_groups", "ledgers"):
            c.execute(text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))
    return rows


# --- seed (new companies) -----------------------------------------------------
def test_seed_creates_group_and_ledger(db, set_tenant):
    org, a, _b = two_companies(db)
    set_tenant(org, a)
    seed_masters(db, org, a)
    led = repo.SqlLedgerRepo(db).find_by_code(a, coa.CODE_STOCK_IN_HAND)
    grp = repo.SqlAccountGroupRepo(db).get(led.account_group_id)
    parent = repo.SqlAccountGroupRepo(db).get(grp.parent_id)
    assert (led.name, grp.name, grp.nature, parent.name) == (
        "Stock-in-Hand", "Stock-in-Hand", "asset", "Current Assets")
    seed_masters(db, org, a)                       # idempotent
    assert sum(1 for x in repo.SqlLedgerRepo(db).list_for_company(a)
               if x.code == coa.CODE_STOCK_IN_HAND) == 1


# --- RLS + immutability --------------------------------------------------------
def _stock_fixture(db, set_tenant, org, co, *, item_name="Widget"):
    set_tenant(org, co)
    seed_masters(db, org, co)
    fy = make_fy(db, org, co)
    stock = repo.SqlStockRepo(db)
    item = stock.create_item(org_id=org, company_id=co, name=item_name,
                             unit="NOS", hsn_sac=None, gst_rate=Decimal("18"),
                             reorder_level=None, created_by=None)
    led = repo.SqlLedgerRepo(db)
    vt = repo.SqlVoucherTypeRepo(db).find_by_code(co, "PURCHASE")
    v = repo.SqlVoucherRepo(db).create_draft(
        org_id=org, company_id=co, fy_id=fy.id, voucher_type_id=vt.id,
        date=dt.date(2026, 4, 5),
        lines=[DraftLineInput(ledger_id=led.find_by_code(co, "CASH").id,
                              debit=Decimal("100.00")),
               DraftLineInput(ledger_id=led.find_by_code(co, "CAPITAL").id,
                              credit=Decimal("100.00"))],
        items=[ItemLineInput(stock_item_id=item.id, qty=Decimal("2"),
                             unit="NOS", rate=Decimal("50"),
                             value=Decimal("100.00"))])
    entry, = stock.add_entries(
        org_id=org, company_id=co, fy_id=fy.id, voucher_id=v.id,
        entry_date=v.date, entries=[StockEntryInput(
            voucher_item_line_id=v.items[0].id, stock_item_id=item.id,
            kind="purchase", qty=Decimal("2"), value=Decimal("100.00"))])
    return item, v, entry, fy


def _count(db, table):
    return db.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def test_rls_isolates_the_three_tables(db, set_tenant):
    org, a, b = two_companies(db)
    item_a, v_a, _e, _fy = _stock_fixture(db, set_tenant, org, a)
    _stock_fixture(db, set_tenant, org, b, item_name="Gadget")
    for co in (a, b):
        db.flush()
        db.expunge_all()
        set_tenant(org, co)
        for t in ("stock_items", "voucher_item_lines", "stock_entries"):
            assert _count(db, t) == 1, (t, co)
    # B cannot see A's item
    assert repo.SqlStockRepo(db).get_item(item_a.id) is None
    # …nor store a line that references it (composite FK on (company, item))
    vt = repo.SqlVoucherTypeRepo(db).find_by_code(b, "PURCHASE")
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.execute(text(
                "INSERT INTO voucher_item_lines (org_id, company_id, voucher_id,"
                " line_no, stock_item_id, qty, unit, rate, value) SELECT "
                ":o, :c, v.id, 9, :i, 1, 'NOS', 1, 1 FROM vouchers v "
                "WHERE v.voucher_type_id = :vt LIMIT 1"),
                {"o": org, "c": b, "i": item_a.id, "vt": vt.id})
    # …nor write a row into A's tenant
    with pytest.raises(DBAPIError) as exc:
        with db.begin_nested():
            db.execute(text(
                "INSERT INTO stock_items (org_id, company_id, name, gst_rate) "
                "VALUES (:o, :c, 'Sneaky', 18)"), {"o": org, "c": a})
    assert "row-level security" in str(exc.value)


def test_stock_entries_are_immutable(db, set_tenant):
    org, a, _b = two_companies(db)
    _item, _v, entry, _fy = _stock_fixture(db, set_tenant, org, a)
    for sql in ("UPDATE stock_entries SET qty = 5 WHERE id = :i",
                "DELETE FROM stock_entries WHERE id = :i"):
        with pytest.raises(DBAPIError) as exc:
            with db.begin_nested():
                db.execute(text(sql), {"i": entry.id})
        assert "append-only" in str(exc.value)


def test_sign_rule_is_enforced(db, set_tenant):
    org, a, _b = two_companies(db)
    item, v, _entry, fy = _stock_fixture(db, set_tenant, org, a)
    stock = repo.SqlStockRepo(db)
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            stock.add_entries(
                org_id=org, company_id=a, fy_id=fy.id, voucher_id=v.id,
                entry_date=v.date, entries=[StockEntryInput(
                    voucher_item_line_id=v.items[0].id, stock_item_id=item.id,
                    kind="sales", qty=Decimal("2"), value=Decimal("1"))])
