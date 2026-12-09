"""Plan 0018 A5: the GST backfill data migration.

On a throwaway database at the A1 schema (``c5e2a8d9f4b1``), legacy-style
vouchers (no GST columns — created the way the code before plan 0018 did): the
upgrade fills identity + gst lines or marks ``incomplete``, never touches the
journal, trial balance, P&L or balance sheet, and a second run changes nothing.
Skips without ``TEST_DATABASE_URL``."""
from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url, set_rls_context
from app.domain import coa
from app.domain.validate import gstin_checksum
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput
from app.services import corrections, ledgers as ledger_service
from app.services import reports, trial_balance, vouchers

from _c3_helpers import make_draft, make_fy, post, posting_ports, seed_masters
from test_cash_bank_backfill_migration import TEST_DATABASE_URL, _cfg

from _schema_shims import add_company_c1

_REV_BEFORE = "c5e2a8d9f4b1"
_REV = "d7f3b6a1c8e2"
AS_OF = "2026-12-31"
GSTIN = "29BBBBB0000B1Z" + gstin_checksum("29BBBBB0000B1Z")


@pytest.fixture()
def db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    name = "ledgerflow_gst_backfill_test"
    admin = create_engine(base.set(database="postgres"),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    yield base.set(database=name).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"), {"d": name})
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
    admin.dispose()


@contextmanager
def _tenant(engine, org, co):
    with Session(engine) as s, s.begin():
        set_rls_context(s, org, co)
        yield s


def _party(db, org, co, kind, name, state, gstin=None):
    return ledger_service.create_ledger(
        ledger_service.NewLedger(kind=kind, name=name, state_code=state,
                                 gstin=gstin),
        org_id=org, company_id=co, actor_user_id=None,
        groups=repo.SqlAccountGroupRepo(db), ledgers=repo.SqlLedgerRepo(db),
        parties=repo.SqlPartyRepo(db), audit_repo=repo.SqlAuditLogRepo(db))


def _fixture(engine):
    """Legacy vouchers: (name → voucher id)."""
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="GST Firm")
        co = repo.SqlCompanyRepo(s).create(
            org.id, {"name": "Co", "gstin": "", "state_code": "27"}).id
        org = org.id
    out = {}
    with _tenant(engine, org, co) as db:
        seed_masters(db, org, co)
        fy = make_fy(db, org, co)
        led = repo.SqlLedgerRepo(db)
        groups = repo.SqlAccountGroupRepo(db)
        types = repo.SqlVoucherTypeRepo(db)
        from app.services import masters_seed
        nom = dict(org_id=org, company_id=co, groups=groups, ledgers=led)
        s18 = masters_seed.resolve_sales_nominal(rate=18, **nom)
        p18 = masters_seed.resolve_purchase_nominal(rate=18, **nom)
        p5 = masters_seed.resolve_purchase_nominal(rate=5, **nom)
        code = lambda c: led.find_by_code(co, c)          # noqa: E731
        acme = _party(db, org, co, "customer", "Acme", "29")
        reg = _party(db, org, co, "supplier", "Reg Supplier", "29", GSTIN)
        unreg = _party(db, org, co, "supplier", "Small Supplier", "27")
        rent = led.create(org_id=org, company_id=co, name="Misc Expense",
                          account_group_id=groups.find_by_name(
                              co, "Indirect Expenses").id)
        cash = code(coa.CODE_CASH)
        vt = lambda c: types.find_by_code(co, c).id       # noqa: E731
        item = repo.SqlStockRepo(db).create_item(
            org_id=org, company_id=co, name="Rod", unit="KGS", hsn_sac="7208",
            gst_rate=D("18"), reorder_level=None, created_by=None)
        item5 = repo.SqlStockRepo(db).create_item(
            org_id=org, company_id=co, name="Bolt", unit="NOS", hsn_sac="7318",
            gst_rate=D("5"), reorder_level=None, created_by=None)

        def L(ledger, dr=None, cr=None):
            return DraftLineInput(ledger_id=ledger.id,
                                  debit=D(dr or 0), credit=D(cr or 0))

        def draft(name, vtype, date, lines, **kw):
            v = vouchers.create_draft(
                repo.SqlVoucherRepo(db), org_id=org, company_id=co,
                fy_id=fy.id, voucher_type_id=vt(vtype), date=date,
                lines=lines, ledger_repo=led,
                financial_year_repo=repo.SqlFinancialYearRepo(db),
                voucher_type_repo=types, stock_repo=repo.SqlStockRepo(db),
                **kw)
            out[name] = v.id
            return v

        d = lambda day: dt.date(2026, 11, day)             # noqa: E731
        post(db, draft("sales_inter", "SALES", d(1), [
            L(acme, dr="1180"), L(s18, cr="1000"),
            L(code(coa.CODE_OUTPUT_IGST), cr="180")]).id)
        draft("purchase_reg_no_inv", "PURCHASE", d(2), [
            L(p18, dr="1000"), L(code(coa.CODE_INPUT_IGST), dr="180"),
            L(reg, cr="1180")])
        post(db, out["purchase_reg_no_inv"])
        # purchase linked to a reviewed document: supplier invoice no. + date
        doc = repo.SqlDocumentRepo(db).create(
            org_id=org, company_id=co, filename="inv.pdf")
        db.execute(text("UPDATE documents SET extraction_json = CAST(:j AS jsonb)"
                        " WHERE id = :i"), {"i": doc.id, "j":
                        '{"invoices":[{"invoice_number":"INV-9",'
                        '"invoice_date":"2026-11-02"}]}'})
        draft("purchase_from_doc", "PURCHASE", d(3), [
            L(p18, dr="200"), L(code(coa.CODE_INPUT_IGST), dr="36"),
            L(reg, cr="236")], source="extraction",
            source_document_id=doc.id, source_item_key=0)
        post(db, out["purchase_from_doc"])
        draft("purchase_items", "PURCHASE", d(4), [
            L(p18, dr="100"), L(p5, dr="100"),
            L(code(coa.CODE_INPUT_CGST), dr="11.50"),
            L(code(coa.CODE_INPUT_SGST), dr="11.50"),
            L(unreg, cr="223")], items=[
            ItemLineInput(stock_item_id=item.id, qty=D("2"), unit="KGS",
                          rate=D("50"), value=D("100"), gst_rate=D("18")),
            ItemLineInput(stock_item_id=item5.id, qty=D("4"), unit="NOS",
                          rate=D("25"), value=D("100"), gst_rate=D("5"))])
        post(db, out["purchase_items"], stock_repo=repo.SqlStockRepo(db),
             account_group_repo=groups)
        draft("sales_not_derivable", "SALES", d(5), [
            L(acme, dr="100"), L(rent, cr="100")])
        post(db, out["sales_not_derivable"])
        draft("purchase_draft", "PURCHASE", d(6), [
            L(p18, dr="500"), L(code(coa.CODE_INPUT_CGST), dr="45"),
            L(code(coa.CODE_INPUT_SGST), dr="45"), L(unreg, cr="590")])
        draft("sales_cancelled", "SALES", d(7), [
            L(acme, dr="118"), L(s18, cr="100"),
            L(code(coa.CODE_OUTPUT_IGST), cr="18")])
        post(db, out["sales_cancelled"])
        res = corrections.cancel_voucher(
            ports=posting_ports(db), voucher_id=out["sales_cancelled"],
            reason="x")
        out["cancel_contra"] = res.cancelled_by_voucher_id
        draft("payment", "PAYMENT", d(8), [
            L(reg, dr="100"), L(cash, cr="100")])
    return org, co, fy.id, out


def _snapshot(engine, org, co, fy_id):
    """The journal + vouchers' non-GST columns + TB/P&L/BS figures."""
    with _tenant(engine, org, co) as db:
        def rows(sql):
            return [dict(r) for r in db.execute(text(sql)).mappings()]
        raw = {
            "entries": rows("SELECT * FROM ledger_entries ORDER BY id"),
            "lines": rows("SELECT * FROM voucher_lines ORDER BY id"),
            "vouchers": rows(
                "SELECT id, number, date, status, narration, fy_id, "
                "voucher_type_id, updated_at FROM vouchers ORDER BY id"),
        }
        ports = reports.ReportPorts(
            entry_repo=repo.SqlLedgerEntryRepo(db),
            ledger_repo=repo.SqlLedgerRepo(db),
            group_repo=repo.SqlAccountGroupRepo(db),
            stock_repo=repo.SqlStockRepo(db),
            company_repo=repo.SqlCompanyRepo(db))
        fy = repo.SqlFinancialYearRepo(db).get(fy_id)
        tb = trial_balance.trial_balance(
            entry_repo=ports.entry_repo, ledger_repo=ports.ledger_repo,
            account_group_repo=ports.group_repo, fy_id=fy_id)
        pnl = reports.profit_and_loss(ports=ports, company_id=co, fy=fy,
                                      date_to=AS_OF).statement
        sheet = reports.balance_sheet(ports=ports, company_id=co, fy=fy,
                                      as_of=AS_OF).sheet
        figures = {
            "tb": sorted((str(x.ledger_id), x.debit, x.credit)
                         for x in tb.lines),
            "tb_totals": (tb.total_debit, tb.total_credit, tb.balanced),
            "net_profit": pnl.net_profit,
            "sheet": (sheet.assets.total, sheet.liabilities.total,
                      sheet.equity.total, sheet.equity_and_liabilities_total,
                      sheet.balanced, sheet.difference)}
        return raw, figures


def _gst(engine, org, co):
    with _tenant(engine, org, co) as db:
        v = {r.id: dict(r._mapping) for r in db.execute(text(
            "SELECT id, party_gstin, place_of_supply, party_invoice_no, "
            "party_invoice_date, external_invoice_no, gst_detail_status "
            "FROM vouchers"))}
        gl = [tuple(r) for r in db.execute(text(
            "SELECT voucher_id, line_no, hsn_sac, gst_rate, taxable_value, "
            "igst, cgst, sgst, cess, qty, uqc FROM voucher_gst_lines "
            "ORDER BY voucher_id, line_no"))]
        return v, gl


def test_backfill_fills_or_flags_without_touching_the_books(db_url):
    from alembic import command
    cfg = _cfg(db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(db_url)
    with engine.begin() as conn:       # the models carry the plan 0018 B1 columns
        for col, typ in (("against_voucher_id", "uuid"),
                         ("original_invoice_no", "varchar(32)"),
                         ("original_invoice_date", "date"),
                         ("note_reason", "varchar(16)")):
            conn.execute(text(f"ALTER TABLE vouchers ADD COLUMN {col} {typ}"))
    add_company_c1(engine)                # plan 0018 C1 column
    org, co, fy_id, ids = _fixture(engine)
    before = _snapshot(engine, org, co, fy_id)
    v0, gl0 = _gst(engine, org, co)
    assert all(r["gst_detail_status"] is None for r in v0.values()) and not gl0

    command.upgrade(cfg, _REV)
    after = _snapshot(engine, org, co, fy_id)
    assert after == before                       # journal, TB, P&L, BS identical
    v, gl = _gst(engine, org, co)
    st = {k: v[i]["gst_detail_status"] for k, i in ids.items()}
    assert st == {
        "sales_inter": "complete", "purchase_reg_no_inv": "incomplete",
        "purchase_from_doc": "complete", "purchase_items": "complete",
        "sales_not_derivable": "incomplete", "purchase_draft": "complete",
        "sales_cancelled": "complete",
        "cancel_contra": None, "payment": None}, st
    tally = [r["gst_detail_status"] for r in v.values()]
    assert (tally.count("complete"), tally.count("incomplete")) == (5, 2)
    row = lambda k: v[ids[k]]                              # noqa: E731
    assert row("sales_inter")["place_of_supply"] == "29"   # customer's state
    assert row("purchase_reg_no_inv")["party_gstin"] == GSTIN
    assert row("purchase_reg_no_inv")["place_of_supply"] == "27"
    assert row("purchase_from_doc")["party_invoice_no"] == "INV-9"
    assert row("purchase_from_doc")["party_invoice_date"] == dt.date(2026, 11, 2)
    assert row("purchase_items")["party_gstin"] is None    # unregistered
    mine = lambda k: [x[1:] for x in gl if x[0] == ids[k]]  # noqa: E731
    assert mine("purchase_items") == [
        (1, "7318", D("5.0000"), D("100.00"), D("0.00"), D("2.50"),
         D("2.50"), D("0.00"), D("4.000"), "NOS"),
        (2, "7208", D("18.0000"), D("100.00"), D("0.00"), D("9.00"),
         D("9.00"), D("0.00"), D("2.000"), "KGS")]
    assert mine("sales_inter") == [
        (1, None, D("18.0000"), D("1000.00"), D("180.00"), D("0.00"),
         D("0.00"), D("0.00"), None, None)]
    assert mine("sales_not_derivable") == []

    # idempotent: undo the (no-op) downgrade and run again — nothing changes
    command.downgrade(cfg, _REV_BEFORE)
    command.upgrade(cfg, _REV)
    assert _gst(engine, org, co) == (v, gl)
    assert _snapshot(engine, org, co, fy_id) == before
    with engine.connect() as c:
        assert c.execute(text(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = "
            "'voucher_gst_lines'")).scalar()
    engine.dispose()
