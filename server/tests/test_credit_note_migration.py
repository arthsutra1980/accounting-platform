"""Plan 0018 B1 — credit / debit notes: voucher columns, stock return kinds and
the seeded voucher types: up/down/up, single head, models == schema, seed for
existing companies (idempotent), CHECKs."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.domain import coa

from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

from _schema_shims import add_company_c1

_REV_BEFORE = "d7f3b6a1c8e2"
_REV = "e9b3d5f7a2c4"


def _cols(conn):
    return {r[0] for r in conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='vouchers'"))}


def test_up_down_up_single_head_models_match(throwaway_db_url):  # noqa: F811
    from alembic import command
    from alembic.script import ScriptDirectory
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        assert not ({"against_voucher_id", "original_invoice_no",
                     "original_invoice_date", "note_reason"} & _cols(c))
        assert "sales_return" not in c.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname LIKE '%stock_entries_kind'")).scalar()
    command.upgrade(cfg, "head")
    command.check(cfg)
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1                # plan 0018 C1 now follows _REV
    assert _REV in {r.revision for r in ScriptDirectory.from_config(
        cfg).walk_revisions("base", heads[0])}
    with engine.connect() as c:
        assert {"against_voucher_id", "original_invoice_no",
                "original_invoice_date", "note_reason"} <= _cols(c)
    engine.dispose()


def test_seed_existing_companies_is_idempotent(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Notes Firm")
        co_a = repo.SqlCompanyRepo(s).create(
            org.id, {"name": "A", "gstin": "", "state_code": "27"}).id
        co_b = repo.SqlCompanyRepo(s).create(
            org.id, {"name": "B", "gstin": "", "state_code": "27"}).id
        org = org.id
    # company A has the seven legacy types; company B already holds a user
    # type that squats the name "Credit Note" (must be left alone)
    for co in (co_a, co_b):
        with Session(engine) as s, s.begin():
            set_rls_context(s, org, co)
            for spec in coa.DEFAULT_VOUCHER_TYPES:
                if spec.code in ("CREDIT_NOTE", "DEBIT_NOTE"):
                    continue
                repo.SqlVoucherTypeRepo(s).create(
                    org_id=org, company_id=co, name=spec.name, code=spec.code,
                    nature=spec.nature, number_prefix=spec.number_prefix,
                    number_width=spec.number_width, is_system=True)
    with Session(engine) as s, s.begin():
        set_rls_context(s, org, co_b)
        repo.SqlVoucherTypeRepo(s).create(
            org_id=org, company_id=co_b, name="Credit Note", code="CN_USER",
            nature="journal", number_prefix="X", number_width=4,
            is_system=False)

    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    command.upgrade(cfg, _REV)            # a second run adds nothing more

    def types(co):
        with Session(engine) as s, s.begin():
            set_rls_context(s, org, co)
            return {(t.code, t.nature, t.number_prefix, t.number_width,
                     t.is_system)
                    for t in repo.SqlVoucherTypeRepo(s).list_for_company(co)
                    if "NOTE" in t.code or t.code == "CN_USER"}
    a = types(co_a)
    assert a == {("CREDIT_NOTE", "credit_note", "CN", 4, True),
                 ("DEBIT_NOTE", "debit_note", "DN", 4, True)}
    b = types(co_b)
    assert ("DEBIT_NOTE", "debit_note", "DN", 4, True) in b
    assert not any(t[0] == "CREDIT_NOTE" for t in b)      # name was taken
    assert ("CN_USER", "journal", "X", 4, False) in b
    engine.dispose()


def test_note_reason_and_stock_kind_checks(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        defs = {r[0]: r[1] for r in c.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname IN ('ck_stock_entries_kind', "
            "'ck_stock_entries_sign', 'ck_vouchers_note_reason')"))}
    assert "purchase_return" in defs["ck_stock_entries_kind"]
    assert "sales_return" in defs["ck_stock_entries_kind"]
    assert "purchase_return" in defs["ck_stock_entries_sign"]
    assert "price_change" in defs["ck_vouchers_note_reason"]
    engine.dispose()
