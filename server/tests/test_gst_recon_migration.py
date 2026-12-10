"""Plan 0018 D1 — GST reconciliation tables: migration up/down/up with one head
and no model drift, RLS ENABLE + FORCE, and the write-once triggers (a raw
UPDATE / DELETE on every table raises)."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.adapters.persistence import models as m
from app.adapters.persistence.db import set_rls_context

from _c3_helpers import two_companies
from test_cash_bank_backfill_migration import _cfg
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)

_REV_BEFORE = "f2c8a4d6e1b9"
_REV = "b7d4e2a9c6f1"
_TABLES = ("gst_recon_runs", "gst_recon_portal_rows", "gst_recon_results",
           "gst_recon_actions")


def test_migration_up_down_up_single_head(throwaway_db_url):  # noqa: F811
    from alembic import command
    from alembic.script import ScriptDirectory
    cfg = _cfg(throwaway_db_url)
    command.upgrade(cfg, _REV)
    command.downgrade(cfg, _REV_BEFORE)
    engine = create_engine(throwaway_db_url)
    with engine.connect() as c:
        for t in _TABLES:
            assert c.execute(text(f"SELECT to_regclass('{t}')")).scalar() \
                is None
        assert c.execute(text(
            "SELECT count(*) FROM pg_proc WHERE proname = "
            "'gst_recon_immutable'")).scalar() == 0
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1                  # later phases chain on top
    with engine.connect() as c:
        for t in _TABLES:
            forced, enabled = c.execute(text(
                "SELECT relforcerowsecurity, relrowsecurity FROM pg_class "
                "WHERE relname = :t"), {"t": t}).one()
            assert forced and enabled, t
            assert c.execute(text(
                "SELECT count(*) FROM pg_trigger WHERE tgname = :n"),
                {"n": f"trg_{t}_immutable"}).scalar() == 1
    engine.dispose()


def _rows(db):
    org, a, _b = two_companies(db)
    set_rls_context(db, org, a)
    run = m.GstReconRun(
        org_id=org, company_id=a, period="2026-05",
        period_from=date(2026, 5, 1), period_to=date(2026, 5, 31),
        source_kind="gstr2a", file_name="2a.xlsx",
        file_ref="local:org/x/2a.xlsx", file_sha256="0" * 64,
        config={"tolerance": "1.00", "date_window_days": 7}, status="ready",
        counts={"matched": 1})
    db.add(run)
    db.flush()
    row = m.GstReconPortalRow(
        org_id=org, company_id=a, run_id=run.id, row_no=1, sheet="B2B",
        doc_type="invoice", supplier_gstin="27AAKCS1234M1Z3",
        doc_no="AT/001", doc_no_norm="AT001", lines=[])
    db.add(row)
    db.flush()
    result = m.GstReconResult(
        org_id=org, company_id=a, run_id=run.id, portal_row_id=row.id,
        outcome="missing_in_books")
    db.add(result)
    db.flush()
    action = m.GstReconAction(
        org_id=org, company_id=a, run_id=run.id, result_id=result.id,
        action="ignore", note="not ours")
    db.add(action)
    db.flush()
    return {"gst_recon_runs": run.id, "gst_recon_portal_rows": row.id,
            "gst_recon_results": result.id, "gst_recon_actions": action.id}


@pytest.mark.parametrize("table", _TABLES)
@pytest.mark.parametrize("sql", [
    "UPDATE {t} SET company_id = company_id WHERE id = :id",
    "DELETE FROM {t} WHERE id = :id"])
def test_raw_update_or_delete_raises(db, table, sql):
    ids = _rows(db)
    nested = db.begin_nested()
    with pytest.raises(DBAPIError, match="(?i)immutable"):
        db.execute(text(sql.format(t=table)), {"id": ids[table]})
    nested.rollback()


def test_checks_refuse_bad_values(db):
    ids = _rows(db)
    run_id = ids["gst_recon_runs"]
    row = db.get(m.GstReconRun, run_id)
    for bad in (
            "INSERT INTO gst_recon_results (org_id, company_id, run_id, "
            "outcome) VALUES (:o, :c, :r, 'matched')",        # no side
            "INSERT INTO gst_recon_results (org_id, company_id, run_id, "
            "voucher_id, outcome) VALUES (:o, :c, :r, NULL, 'weird')",
            "INSERT INTO gst_recon_actions (org_id, company_id, run_id, "
            "result_id, action) VALUES (:o, :c, :r, :x, 'link')"):
        nested = db.begin_nested()
        with pytest.raises(DBAPIError):
            db.execute(text(bad), {"o": row.org_id, "c": row.company_id,
                                   "r": run_id,
                                   "x": ids["gst_recon_results"]})
        nested.rollback()


def test_rows_cannot_point_into_another_companys_run(db):
    ids = _rows(db)
    run = db.get(m.GstReconRun, ids["gst_recon_runs"])
    other = db.execute(text(
        "SELECT id FROM companies WHERE org_id = :o AND id <> :c"),
        {"o": run.org_id, "c": run.company_id}).scalar()
    set_rls_context(db, run.org_id, other)
    nested = db.begin_nested()
    with pytest.raises(DBAPIError):      # composite FK (company_id, run_id)
        db.execute(text(
            "INSERT INTO gst_recon_portal_rows (org_id, company_id, run_id, "
            "row_no, doc_type, supplier_gstin, doc_no, doc_no_norm) VALUES "
            "(:o, :c, :r, 9, 'invoice', 'X', 'A', 'A')"),
            {"o": run.org_id, "c": other, "r": run.id})
    nested.rollback()
    assert uuid.UUID(str(other)) != run.company_id
