"""Plan 0016 BE4: the Sundry Debtors / Sundry Creditors sub-group data migration.

On a throwaway database at ``d2a6f8c4b1e7``, with Fixture S seeded the way the
code before plan 0016 seeded it: upgrade moves exactly the control and party
ledgers, every report total stays the same, a second run changes nothing, a
clashing user group aborts the upgrade, and downgrade puts every ledger back.
Skips without ``TEST_DATABASE_URL``.
"""
from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url, set_rls_context
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput
from app.services import ledgers as ledger_service
from app.services import masters_seed, reports, trial_balance

from _c3_helpers import make_draft, make_fy, post, seed_masters
from _schema_shims import add_company_c1
from test_cash_bank_backfill_migration import TEST_DATABASE_URL, _cfg

_REV_BEFORE = "d2a6f8c4b1e7"
_REV = "a4c9e1f7b3d5"

DEBTORS, CREDITORS = "Sundry Debtors", "Sundry Creditors"
ASSETS, LIABILITIES = "Current Assets", "Current Liabilities"
NARSINGH = "Narsingh Prasad Bishnu Prasad"
AS_OF = "2026-12-31"

# Fixture S: ledger → (group before, group after)
MOVES = {
    DEBTORS: (ASSETS, DEBTORS),
    CREDITORS: (LIABILITIES, CREDITORS),
    "ABC Retailers": (ASSETS, DEBTORS),
    NARSINGH: (LIABILITIES, CREDITORS),
    "Vijay Traders": (LIABILITIES, CREDITORS),
    "Office Deposit": (ASSETS, ASSETS),
}


@pytest.fixture()
def db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    name = "ledgerflow_sundry_subgroups_test"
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


def _seed_as_before(monkeypatch, db, org, co):
    """The masters seed as it was before plan 0016: no sub-groups, control
    ledgers directly in the primary groups."""
    subs = {DEBTORS: ASSETS, CREDITORS: LIABILITIES}
    with monkeypatch.context() as m:
        m.setattr(coa, "DEFAULT_GROUPS", tuple(
            g for g in coa.DEFAULT_GROUPS if g.name not in subs))
        m.setattr(coa, "SYSTEM_LEDGERS", tuple(
            coa.LedgerSpec(x.code, x.name, subs.get(x.group, x.group),
                           x.alt_name) for x in coa.SYSTEM_LEDGERS))
        seed_masters(db, org, co)


def _companies(engine, *names):
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)
    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Sundry Firm")
        ids = [repo.SqlCompanyRepo(s).create(
            org.id, {"name": n, "gstin": ""}).id for n in names]
        return org.id, ids


def _party(db, org, co, kind, name):
    return ledger_service.create_ledger(
        ledger_service.NewLedger(kind=kind, name=name, state_code="21"),
        org_id=org, company_id=co, actor_user_id=None,
        groups=repo.SqlAccountGroupRepo(db), ledgers=repo.SqlLedgerRepo(db),
        parties=repo.SqlPartyRepo(db), audit_repo=repo.SqlAuditLogRepo(db))


def _plain(db, org, co, name, group):
    g = repo.SqlAccountGroupRepo(db).find_by_name(co, group)
    return repo.SqlLedgerRepo(db).create(
        org_id=org, company_id=co, account_group_id=g.id, name=name)


def _user_group(db, org, co, name, parent):
    groups = repo.SqlAccountGroupRepo(db)
    p = groups.find_by_name(co, parent)
    return groups.create(org_id=org, company_id=co, name=name,
                         nature=p.nature, parent_id=p.id, is_system=False)


def _plan_0018_schema(engine):
    """This test seeds vouchers through the ORM at the pre-0018 schema, but the
    models now carry the plan 0018 GST columns/table; add the bare minimum so
    the ORM can read and write (the test never migrates past ``_REV``)."""
    with engine.begin() as conn:
        for col, typ in (("party_invoice_no", "varchar(32)"),
                         ("party_invoice_date", "date"),
                         ("external_invoice_no", "varchar(32)"),
                         ("place_of_supply", "varchar(2)"),
                         ("party_gstin", "varchar(15)"),
                         ("gst_detail_status", "varchar(12)"),
                         # plan 0018 B1 columns (the models are newer too)
                         ("against_voucher_id", "uuid"),
                         ("original_invoice_no", "varchar(32)"),
                         ("original_invoice_date", "date"),
                         ("note_reason", "varchar(16)")):
            conn.execute(text(f"ALTER TABLE vouchers ADD COLUMN {col} {typ}"))
        conn.execute(text(
            "ALTER TABLE companies ADD COLUMN IF NOT EXISTS gst_filing_frequency "
            "varchar(16) NOT NULL DEFAULT 'monthly'"))   # plan 0018 C1
        conn.execute(text(
            "CREATE TABLE voucher_gst_lines (id uuid PRIMARY KEY DEFAULT "
            "gen_random_uuid(), org_id uuid NOT NULL, company_id uuid NOT "
            "NULL, voucher_id uuid NOT NULL REFERENCES vouchers(id) ON "
            "DELETE CASCADE, line_no int NOT NULL, hsn_sac varchar(8), "
            "gst_rate numeric(9,4) NOT NULL, taxable_value numeric(18,2) NOT "
            "NULL, igst numeric(18,2) NOT NULL DEFAULT 0, cgst numeric(18,2) "
            "NOT NULL DEFAULT 0, sgst numeric(18,2) NOT NULL DEFAULT 0, cess "
            "numeric(18,2) NOT NULL DEFAULT 0, qty numeric(18,3), uqc "
            "varchar(8))"))


def _fixture_s(monkeypatch, engine):
    _plan_0018_schema(engine)
    org, (co,) = _companies(engine, "Fixture S")
    with _tenant(engine, org, co) as db:
        _seed_as_before(monkeypatch, db, org, co)
        fy = make_fy(db, org, co)
        led = repo.SqlLedgerRepo(db)
        abc = _party(db, org, co, "customer", "ABC Retailers")
        nar = _party(db, org, co, "supplier", NARSINGH)
        vijay = _party(db, org, co, "supplier", "Vijay Traders")
        _plain(db, org, co, "Office Deposit", ASSETS)
        nominals = dict(org_id=org, company_id=co, rate=18,
                        groups=repo.SqlAccountGroupRepo(db), ledgers=led)
        sales = masters_seed.resolve_sales_nominal(**nominals)
        purchases = masters_seed.resolve_purchase_nominal(**nominals)
        debtors = led.find_by_code(co, coa.CODE_SUNDRY_DEBTORS)
        cash = led.find_by_code(co, coa.CODE_CASH)
        types = repo.SqlVoucherTypeRepo(db)
        for day, vtype, dr, cr, amount in (
                (1, "SALES", debtors, sales, "1180.00"),
                (2, "SALES", abc, sales, "2360.00"),
                (3, "PURCHASE", purchases, nar, "700.00"),
                (4, "PURCHASE", purchases, vijay, "1180.00"),
                (5, "PAYMENT", vijay, cash, "1500.00")):
            draft = make_draft(
                db, org, co, fy.id, types.find_by_code(co, vtype).id,
                date=dt.date(2026, 11, day), lines=[
                    DraftLineInput(ledger_id=dr.id, debit=Decimal(amount)),
                    DraftLineInput(ledger_id=cr.id, credit=Decimal(amount))])
            post(db, draft.id)
        return org, co, fy.id


def _groups(engine, org, co):
    """name → (parent name, nature, is_system)"""
    with _tenant(engine, org, co) as db:
        rows = repo.SqlAccountGroupRepo(db).list_for_company(co)
        names = {g.id: g.name for g in rows}
        return {g.name: (names.get(g.parent_id), g.nature, g.is_system)
                for g in rows}


def _placement(engine, org, co):
    """ledger name → group name"""
    with _tenant(engine, org, co) as db:
        return dict(db.execute(text(
            "SELECT l.name, g.name FROM ledgers l "
            "JOIN account_groups g ON g.id = l.account_group_id")).all())


def _raw(engine, org, co):
    """Every column of the company's groups and ledgers, and the journal."""
    with _tenant(engine, org, co) as db:
        def rows(sql):
            return [dict(r) for r in db.execute(text(sql)).mappings()]
        return {
            "groups": rows("SELECT * FROM account_groups ORDER BY id"),
            "ledgers": rows("SELECT * FROM ledgers ORDER BY id"),
            "entries": rows(
                "SELECT ledger_id, count(*) AS n, sum(debit) AS dr, "
                "sum(credit) AS cr FROM ledger_entries "
                "GROUP BY ledger_id ORDER BY ledger_id"),
            "lines": rows("SELECT * FROM voucher_lines ORDER BY id"),
        }


def _reports(engine, org, co, fy_id):
    with _tenant(engine, org, co) as db:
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
        return tb, pnl, sheet


def _totals(report):
    tb, pnl, sheet = report
    return {
        "tb": sorted((str(x.ledger_id), x.debit, x.credit) for x in tb.lines),
        "tb_totals": (tb.total_debit, tb.total_credit, tb.balanced),
        "net_profit": pnl.net_profit,
        "sheet": (sheet.assets.total, sheet.liabilities.total,
                  sheet.equity.total, sheet.equity_and_liabilities_total,
                  sheet.balanced, sheet.difference),
    }


def _assert_rls_forced(engine):
    with engine.connect() as conn:
        for t in ("account_groups", "ledgers"):
            assert conn.execute(text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname = :t"), {"t": t}).scalar(), t


def _revision(engine):
    with engine.connect() as conn:
        return conn.execute(text(
            "SELECT version_num FROM alembic_version")).scalar()


def test_fixture_s_up_rerun_down(db_url, monkeypatch):
    from alembic import command
    cfg = _cfg(db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(db_url)
    try:
        org, co, fy = _fixture_s(monkeypatch, engine)
        placed = _placement(engine, org, co)
        assert {n: placed[n] for n in MOVES} == {
            n: before for n, (before, _) in MOVES.items()}
        assert not {DEBTORS, CREDITORS} & set(_groups(engine, org, co))
        raw = _raw(engine, org, co)
        totals = _totals(_reports(engine, org, co, fy))
        assert totals["net_profit"] == Decimal("1660.00")
        assert totals["sheet"][:2] == (Decimal("3860.00"), Decimal("2200.00"))
        assert totals["sheet"][4] is True

        command.upgrade(cfg, _REV)
        groups = _groups(engine, org, co)
        assert groups[DEBTORS] == (ASSETS, "asset", True)
        assert groups[CREDITORS] == (LIABILITIES, "liability", True)
        # exactly the Fixture S ledgers move; every other ledger stays put
        assert _placement(engine, org, co) == {
            **placed, **{n: after for n, (_, after) in MOVES.items()}}
        after = _raw(engine, org, co)
        assert after["entries"] == raw["entries"]
        assert after["lines"] == raw["lines"]

        def fixed(rows):               # everything but the move itself
            return [{k: v for k, v in r.items()
                     if k not in ("account_group_id", "updated_at")}
                    for r in rows]
        assert fixed(after["ledgers"]) == fixed(raw["ledgers"])   # same ids

        report = _reports(engine, org, co, fy)
        assert _totals(report) == totals
        sheet = report[2]
        current = next(g for g in sheet.assets.groups if g.name == ASSETS)
        sub = next(c for c in current.children if c.name == DEBTORS)
        assert sub.amount == Decimal("3540.00")
        assert current.amount == Decimal("3540.00") and current.ledgers == []
        advance = next(g for g in sheet.assets.groups if g.name == CREDITORS)
        assert advance.moved and [(x.name, x.amount) for x in advance.ledgers
                                  ] == [("Vijay Traders", Decimal("320.00"))]

        # the upgrade run a second time changes nothing (updated_at included)
        command.stamp(cfg, _REV_BEFORE)
        command.upgrade(cfg, _REV)
        assert _raw(engine, org, co) == after
        _assert_rls_forced(engine)

        command.downgrade(cfg, _REV_BEFORE)
        assert _placement(engine, org, co) == placed
        assert not {DEBTORS, CREDITORS} & set(_groups(engine, org, co))
        assert _totals(_reports(engine, org, co, fy)) == totals
        _assert_rls_forced(engine)
    finally:
        engine.dispose()


def test_adopts_an_empty_group_and_handles_partial_charts(db_url, monkeypatch):
    """A user group already in the right place is adopted; parties are split by
    where they sit (not by ``party_type``); a company without the control
    ledger only gains the group; one without the parents is untouched."""
    from alembic import command
    cfg = _cfg(db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(db_url)
    try:
        org, (a, partial, bare) = _companies(engine, "A", "Partial", "Bare")
        with _tenant(engine, org, a) as db:
            _seed_as_before(monkeypatch, db, org, a)
            adopted = _user_group(db, org, a, DEBTORS, ASSETS).id
            # a supplier-type party whose ledger sits with the customers
            dual = _party(db, org, a, "customer", "Dual Traders")
            db.execute(text("UPDATE parties SET party_type = 'supplier' "
                            "WHERE id = :i"), {"i": dual.party_id})
        with _tenant(engine, org, partial) as db:
            repo.SqlAccountGroupRepo(db).create(
                org_id=org, company_id=partial, name=ASSETS, nature="asset",
                is_system=True)

        command.upgrade(cfg, _REV)
        with _tenant(engine, org, a) as db:
            g = repo.SqlAccountGroupRepo(db).get(adopted)
            assert g.is_system and g.name == DEBTORS
        assert _placement(engine, org, a)["Dual Traders"] == DEBTORS
        assert _groups(engine, org, partial) == {
            ASSETS: (None, "asset", True), DEBTORS: (ASSETS, "asset", True)}
        assert _groups(engine, org, bare) == {}
    finally:
        engine.dispose()


def _elsewhere(db, org, co):
    return _user_group(db, org, co, DEBTORS, "Fixed Assets")


def _with_plain_ledger(db, org, co):
    _user_group(db, org, co, CREDITORS, LIABILITIES)
    _plain(db, org, co, "Rent Payable", CREDITORS)


def _with_sub_group(db, org, co):
    _user_group(db, org, co, DEBTORS, ASSETS)
    _user_group(db, org, co, "North Zone", DEBTORS)


def _other_case(db, org, co):
    return _user_group(db, org, co, "sundry debtors", ASSETS)


@pytest.mark.parametrize("clash", [_elsewhere, _with_plain_ledger,
                                   _with_sub_group, _other_case])
def test_clashing_user_group_aborts_and_changes_nothing(db_url, monkeypatch,
                                                        clash):
    from alembic import command
    cfg = _cfg(db_url)
    command.upgrade(cfg, _REV_BEFORE)
    engine = create_engine(db_url)
    try:
        org, (clean, co) = _companies(engine, "Clean", "Clash")
        for cid in (clean, co):
            with _tenant(engine, org, cid) as db:
                _seed_as_before(monkeypatch, db, org, cid)
                _party(db, org, cid, "customer", "ABC Retailers")
        with _tenant(engine, org, co) as db:
            clash(db, org, co)
        before = [_raw(engine, org, c) for c in (clean, co)]

        with pytest.raises(DBAPIError) as exc:
            command.upgrade(cfg, _REV)
        message = str(exc.value.orig)
        assert "plan 0016 migration aborted" in message
        assert str(co) in message and str(clean) not in message
        assert _revision(engine) == _REV_BEFORE
        assert [_raw(engine, org, c) for c in (clean, co)] == before
        _assert_rls_forced(engine)
    finally:
        engine.dispose()
