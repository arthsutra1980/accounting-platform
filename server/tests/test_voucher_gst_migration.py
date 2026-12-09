"""Plan 0018 A1 — voucher GST identity columns + voucher_gst_lines: migration
up/down/up, single head, RLS, CHECK, freeze trigger."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.adapters.persistence import models as m
from app.adapters.persistence.db import set_rls_context

from _c3_helpers import seed_masters, two_companies
from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "a4c9e1f7b3d5"
_REV = "c5e2a8d9f4b1"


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
            "SELECT to_regclass('voucher_gst_lines')")).scalar() is None
        assert c.execute(text(
            "SELECT count(*) FROM information_schema.columns WHERE "
            "table_name='vouchers' AND column_name IN ('party_invoice_no',"
            "'party_gstin','gst_detail_status')")).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    with engine.connect() as c:
        forced, enabled = c.execute(text(
            "SELECT relforcerowsecurity, relrowsecurity FROM pg_class "
            "WHERE relname = 'voucher_gst_lines'")).one()
        assert forced and enabled
    engine.dispose()


def _setup(db):
    from _c3_helpers import (balanced_lines, ledgers_by_code, make_draft,
                             make_fy)
    from app.adapters.persistence import repositories as repo
    org, a, b = two_companies(db)
    set_rls_context(db, org, a)
    seed_masters(db, org, a)
    set_rls_context(db, org, b)
    seed_masters(db, org, b)
    set_rls_context(db, org, a)
    fy = make_fy(db, org, a)
    vt = repo.SqlVoucherTypeRepo(db).find_by_code(a, "SALES")
    led = ledgers_by_code(db, a, "CASH", "CAPITAL")
    v = make_draft(db, org, a, fy.id, vt.id, date=date(2026, 5, 1),
                   lines=balanced_lines(led, "CASH", "CAPITAL"))
    return org, a, b, v


def _gst(db, org, co, vid, **kw):
    row = m.VoucherGstLine(
        org_id=org, company_id=co, voucher_id=vid, line_no=kw.pop("line_no", 1),
        hsn_sac="7208", gst_rate=Decimal("18"),
        taxable_value=Decimal("100.00"), cgst=Decimal("9.00"),
        sgst=Decimal("9.00"), **kw)
    db.add(row)
    db.flush()
    return row


def test_check_constraint_and_unique(db):
    org, a, _b, v = _setup(db)
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            _gst(db, org, a, v.id, igst=Decimal("5.00"))   # igst + cgst/sgst
    _gst(db, org, a, v.id, line_no=1)
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            _gst(db, org, a, v.id, line_no=1)              # duplicate line_no


def test_rls_hides_other_company(db):
    org, a, b, v = _setup(db)
    _gst(db, org, a, v.id)
    assert db.execute(text("SELECT count(*) FROM voucher_gst_lines")).scalar() == 1
    set_rls_context(db, org, b)
    assert db.execute(text("SELECT count(*) FROM voucher_gst_lines")).scalar() == 0


def test_posted_voucher_lines_are_frozen(db):
    org, a, _b, v = _setup(db)
    row = _gst(db, org, a, v.id)
    # draft: editable
    db.execute(text("UPDATE voucher_gst_lines SET hsn_sac='9999' "
                    "WHERE id=:i"), {"i": row.id})
    db.execute(text("UPDATE vouchers SET status='posted' WHERE id=:i"),
               {"i": v.id})
    for sql in ("UPDATE voucher_gst_lines SET hsn_sac='1111'",
                "DELETE FROM voucher_gst_lines"):
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text(sql))
    # INSERT is still allowed (backfill / post-time derivation)
    _gst(db, org, a, v.id, line_no=2)
