"""Plan 0021 BE1 — the retention migration: up/down/up with one head and no
model drift, the new columns, their CHECKs and defaults. Alembic runs only
against the throwaway local test DB."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "d8f2b6c4a9e1"
_REV = "e5a9c3d7b1f2"
_COLS = (("organizations", "document_retention_years"),
         ("companies", "document_retention_years"),
         ("documents", "retain_until"), ("documents", "retention_class"),
         ("documents", "original_deleted_at"))


def _has(conn, table, col):
    return conn.execute(text(
        "SELECT count(*) FROM information_schema.columns WHERE table_name = "
        ":t AND column_name = :c"), {"t": table, "c": col}).scalar() == 1


def test_migration_up_down_up_single_head(throwaway_db_url):  # noqa: F811
    from alembic import command
    from alembic.script import ScriptDirectory
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        assert not any(_has(c, t, col) for t, col in _COLS)
        assert c.execute(text(
            "SELECT count(*) FROM pg_indexes WHERE indexname = "
            "'ix_documents_retention_due'")).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    assert ScriptDirectory.from_config(cfg).get_heads() == [_REV]
    with engine.connect() as c:
        assert all(_has(c, t, col) for t, col in _COLS)
        checks = {r[0] for r in c.execute(text(
            "SELECT conname FROM pg_constraint WHERE conname LIKE "
            "'ck_%document_retention_years' OR conname = "
            "'ck_documents_retention_class_valid'"))}
        assert checks == {"ck_organizations_document_retention_years",
                          "ck_companies_document_retention_years",
                          "ck_documents_retention_class_valid"}
        idx = c.execute(text(
            "SELECT indexdef FROM pg_indexes WHERE indexname = "
            "'ix_documents_retention_due'")).scalar()
        assert "retain_until" in idx
        assert "storage_ref IS NOT NULL" in idx
        assert "original_deleted_at IS NULL" in idx
        dflt = c.execute(text(
            "SELECT column_default, is_nullable FROM "
            "information_schema.columns WHERE table_name = 'organizations' "
            "AND column_name = 'document_retention_years'")).one()
        assert dflt[0] == "8" and dflt[1] == "NO"
        assert c.execute(text(
            "SELECT is_nullable FROM information_schema.columns WHERE "
            "table_name = 'companies' AND column_name = "
            "'document_retention_years'")).scalar() == "YES"
    engine.dispose()


def test_checks_and_defaults(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(throwaway_db_url)
    with engine.begin() as c:
        oid = c.execute(text(
            "INSERT INTO organizations (name) VALUES ('Ret Org') "
            "RETURNING id")).scalar()
        assert c.execute(text(
            "SELECT document_retention_years FROM organizations WHERE "
            "id = :i"), {"i": oid}).scalar() == 8
    for sql in (
            "UPDATE organizations SET document_retention_years = 9",
            "UPDATE organizations SET document_retention_years = NULL"):
        with pytest.raises((IntegrityError, Exception)):
            with engine.begin() as c:
                c.execute(text(sql))
    with engine.begin() as c:
        c.execute(text("UPDATE organizations SET "
                       "document_retention_years = 12"))
    engine.dispose()
