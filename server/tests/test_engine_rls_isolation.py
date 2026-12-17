"""Phase C6.2 — two-company RLS isolation across the whole Module-6 engine.

The per-phase suites each spot-check isolation for the tables they introduced.
This module is the systematic version: **every** Module-6 table, and every engine
path, with both companies holding real data produced by the real engine flows.
Plan 0005 (D4.2) added the ``documents`` table (with its stored-original
columns) to the table loops, the routes that plan introduced, and the blob layer.

Both companies live in the **same organization**, so ``org_id`` cannot separate
them — only the ``company_id`` half of the policy does. That is the hardest case.

Guards against a vacuous pass:
  * the DB role must be neither superuser nor ``BYPASSRLS`` (either one silently
    skips even FORCE'd RLS);
  * each table must be populated for both companies;
  * each "0 rows affected" is paired with the same statement affecting rows for
    the owner;
  * a rejected write must fail with the RLS error itself, not some other error;
  * ``switch_to`` empties the ORM identity map, so ``Session.get`` has to ask
    Postgres instead of answering from an object cached under the other company
    (production opens a fresh session per request).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from contextlib import contextmanager
from datetime import timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import _c3_helpers as h
from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import bridge, coa
from app.domain import config as cfg
from app.ports.blob_storage import BlobAccessDenied
from app.ports.ledger_entry_repo import LedgerEntryInput
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput
from app.services import (corrections, document_storage, extraction_bridge,
                          fy_close, masters_seed, periods, posting,
                          trial_balance, vouchers)
from shared.models import Invoice, JournalLine
from test_accounting_api import (_balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code, _new_client,
                                 _org_company, _signin)
from test_bridge_route import _document, _org_two_companies, _reading
from test_fy_routes import _close, _draft, _next_fy, _post, _unlock_april

ENGINE_TABLES = (
    "financial_years", "financial_periods", "account_groups", "ledgers",
    "parties", "voucher_types", "voucher_number_sequences", "vouchers",
    "voucher_lines", "ledger_entries", "audit_logs",
    # plan 0012 — stock items, draft item lines, the immutable stock journal
    "stock_items", "voucher_item_lines", "stock_entries",
    "stock_item_mappings",
    # plan 0015 — stock groups
    "stock_groups",
    # plan 0018 — per (rate, HSN) GST detail of sales/purchase vouchers
    "voucher_gst_lines",
    # plan 0018 D — saved GST reconciliation runs (all write-once)
    "gst_recon_runs", "gst_recon_portal_rows", "gst_recon_results",
    "gst_recon_actions")
_RECON_TABLES = ("gst_recon_runs", "gst_recon_portal_rows",
                 "gst_recon_results", "gst_recon_actions")
# voucher_gst_lines: frozen once its voucher is posted (the fixture posts one)
_IMMUTABLE = ("ledger_entries", "stock_entries",
              "voucher_gst_lines") + _RECON_TABLES
# every table under tenant RLS: the engine's, plus the documents they come from
TENANT_TABLES = ENGINE_TABLES + ("documents",)

_DATE = dt.date(2026, 4, 10)
_NOW = dt.datetime(2026, 4, 11, tzinfo=timezone.utc)
_PARTY = "Acme Supplies"          # deliberately the same name in both companies
_SHA = hashlib.sha256(b"the same file in both companies").hexdigest()


# --- helpers -----------------------------------------------------------------
def _switch_to(db, set_tenant, org_id, company_id):
    db.flush()
    db.expunge_all()
    set_tenant(org_id, company_id)


def _invoice():
    return Invoice(
        direction="purchase", party_name=_PARTY,
        party_gstin="21AAAAA0000A1Z5", party_state_code="21",
        invoice_number="INV-1", invoice_date=_DATE.isoformat(),
        accounting_classification=cfg.purchase_ledger(18.0),
        dominant_gst_rate=18.0,
        journal=[
            JournalLine(ledger=cfg.purchase_ledger(18.0), debit=1000.0),
            JournalLine(ledger=cfg.LEDGER_INPUT_CGST, debit=90.0),
            JournalLine(ledger=cfg.LEDGER_INPUT_SGST, debit=90.0),
            JournalLine(ledger=_PARTY, credit=1180.0)])


def _bridge_repos(db):
    return dict(
        voucher_repo=repo.SqlVoucherRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db),
        party_repo=repo.SqlPartyRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db))


def _tb_repos(db):
    return dict(
        entry_repo=repo.SqlLedgerEntryRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db))


def _populate(db, org_id, company_id):
    """Drive the real engine so all 12 tenant tables hold rows for this company:
    seed → FY + periods → a document → bridge (party + control ledger) → post →
    one spare manual draft."""
    h.seed_masters(db, org_id, company_id)
    fy = h.make_fy(db, org_id, company_id)
    document = repo.SqlDocumentRepo(db).create(
        org_id=org_id, company_id=company_id, filename="invoice.pdf",
        status="extracted", content_sha256=_SHA, byte_size=31,
        content_type="application/pdf",
        storage_ref=f"local:org/{org_id}/company/{company_id}/2026/04/x.pdf")
    bridged = extraction_bridge.extraction_to_draft(
        invoice=_invoice(), org_id=org_id, company_id=company_id, fy_id=fy.id,
        source_document_id=document.id, source_item_key=0, **_bridge_repos(db))
    posted = h.post(db, bridged.id, audit_repo=repo.SqlAuditLogRepo(db))

    vtypes = repo.SqlVoucherTypeRepo(db)
    journal_type = vtypes.find_by_code(company_id, "JOURNAL")
    led = h.ledgers_by_code(
        db, company_id, coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)
    draft = h.make_draft(
        db, org_id, company_id, fy.id, journal_type.id, date=_DATE,
        lines=h.balanced_lines(
            led, coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST))

    ledgers = repo.SqlLedgerRepo(db)
    control = ledgers.find_by_name(company_id, _PARTY)

    # plan 0012: an item + a posted purchase with an item line (stock row)
    stock = repo.SqlStockRepo(db)
    group = repo.SqlStockGroupRepo(db).create(
        org_id=org_id, company_id=company_id, parent_id=None, name="Steel",
        hsn_sac=None, gst_rate=None, created_by=None)
    item = stock.create_item(org_id=org_id, company_id=company_id,
                             name="Widget", unit="NOS", hsn_sac=None,
                             gst_rate=Decimal("18"), reorder_level=None,
                             created_by=None, group_id=group.id)
    nominal = ledgers.find_by_name(company_id, cfg.purchase_ledger(18.0))
    stocked = vouchers.create_draft(
        repo.SqlVoucherRepo(db), org_id=org_id, company_id=company_id,
        fy_id=fy.id, voucher_type_id=vtypes.find_by_code(
            company_id, "PURCHASE").id, date=_DATE,
        lines=[DraftLineInput(ledger_id=nominal.id, debit=Decimal("500.00")),
               DraftLineInput(ledger_id=control.id, credit=Decimal("500.00"))],
        items=[ItemLineInput(stock_item_id=item.id, qty=Decimal("5"),
                             unit="NOS", rate=Decimal("100"),
                             value=Decimal("500.00"))],
        stock_repo=stock)
    h.post(db, stocked.id, stock_repo=stock,
           account_group_repo=repo.SqlAccountGroupRepo(db))
    # plan 0012b: a company-wide mapping description -> item
    repo.SqlStockMappingRepo(db).upsert(
        org_id=org_id, company_id=company_id, party_id=None,
        description_key="widget", stock_item_id=item.id,
        source_document_id=None, actor_user_id=None)
    group = repo.SqlAccountGroupRepo(db).get(control.account_group_id)
    period = repo.SqlFinancialPeriodRepo(db).find(fy.id, 1)
    _recon_run(db, org_id, company_id, posted.id)
    return SimpleNamespace(
        company_id=company_id, fy=fy, period=period, group=group,
        control=control, party_id=control.party_id, journal_type=journal_type,
        draft=draft, posted=posted, document_id=document.id,
        lines=h.balanced_lines(
            led, coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST))


def _recon_run(db, org_id, company_id, voucher_id):
    """plan 0018 D: one saved reconciliation run with a portal row, a result
    pairing it with the posted purchase, and an action."""
    from app.adapters.persistence import models as m
    run = m.GstReconRun(
        org_id=org_id, company_id=company_id, period="2026-04",
        period_from=dt.date(2026, 4, 1), period_to=dt.date(2026, 4, 30),
        source_kind="gstr2a", file_name="2a.xlsx", file_ref="local:x",
        file_sha256=_SHA, config={}, status="ready", counts={})
    db.add(run)
    db.flush()
    row = m.GstReconPortalRow(
        org_id=org_id, company_id=company_id, run_id=run.id, row_no=1,
        doc_type="invoice", supplier_gstin="21AAAAA0000A1Z5", doc_no="INV-1",
        doc_no_norm="INV1", lines=[])
    db.add(row)
    db.flush()
    result = m.GstReconResult(
        org_id=org_id, company_id=company_id, run_id=run.id,
        portal_row_id=row.id, voucher_id=voucher_id, outcome="suggested",
        match_kind="suggested")
    db.add(result)
    db.flush()
    db.add(m.GstReconAction(
        org_id=org_id, company_id=company_id, run_id=run.id,
        result_id=result.id, action="accept"))
    db.flush()


@pytest.fixture()
def tenants(db, set_tenant):
    """Two populated companies in one org. Yields a namespace whose ``use(x)``
    switches the RLS context to that company."""
    org_id, a_id, b_id = h.two_companies(db)

    def use(company_id):
        _switch_to(db, set_tenant, org_id, company_id)

    use(a_id)
    a = _populate(db, org_id, a_id)
    use(b_id)
    b = _populate(db, org_id, b_id)
    return SimpleNamespace(org_id=org_id, a=a, b=b, use=use)


def _rows(db, table):
    """Every row of ``table`` visible under the current context, as JSON."""
    return db.execute(text(
        f"SELECT to_jsonb(t) FROM {table} t ORDER BY t.id")).scalars().all()


def _count(db, table, company_id):
    return db.execute(text(
        f"SELECT count(*) FROM {table} WHERE company_id = :c"),
        {"c": company_id}).scalar()


def _snapshot(db):
    return {table: _rows(db, table) for table in TENANT_TABLES}


@contextmanager
def _savepoint(db):
    """Run a block and always roll it back, leaving the test's txn usable."""
    nested = db.begin_nested()
    try:
        yield
    finally:
        nested.rollback()
        db.expunge_all()


@contextmanager
def _rejected_by_rls(db):
    with _savepoint(db):
        with pytest.raises(DBAPIError) as caught:
            yield
            db.flush()
        assert caught.value.orig.sqlstate == "42501", str(caught.value)
        assert "row-level security" in str(caught.value.orig)


# --- the preconditions that make every other assertion meaningful ------------
def test_role_is_subject_to_rls_and_every_tenant_table_forces_it(db):
    role = db.execute(text(
        "SELECT rolsuper, rolbypassrls FROM pg_roles "
        "WHERE rolname = current_user")).one()
    assert tuple(role) == (False, False), (
        "TEST_DATABASE_URL must use a NOSUPERUSER NOBYPASSRLS role")

    forced = set(db.execute(text(
        "SELECT c.relname FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' "
        "AND c.relrowsecurity AND c.relforcerowsecurity")).scalars())
    # exact set: a new RLS table must be added to this module to be covered
    assert forced == set(TENANT_TABLES)
    # ...and no table that carries tenant columns has been left out of that set
    tenant_shaped = set(db.execute(text(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND column_name = 'company_id'")
    ).scalars())
    assert tenant_shaped - forced == {"memberships"}    # identity plane


# --- table level: reads -------------------------------------------------------
def test_each_company_reads_only_its_own_rows_in_every_table(db, tenants):
    for own, other in ((tenants.a, tenants.b), (tenants.b, tenants.a)):
        tenants.use(own.company_id)
        for table in TENANT_TABLES:
            rows = _rows(db, table)
            assert rows, f"{table}: no own rows, isolation would be vacuous"
            assert {r["company_id"] for r in rows} == {str(own.company_id)}, table
            assert _count(db, table, other.company_id) == 0, table


def test_no_context_or_wrong_org_reads_nothing(db, set_tenant, tenants):
    other_org = repo.SqlOrgRepo(db).create(name="Other Firm").id
    for org_id, company_id in (
            (None, None),                          # no tenant at all
            (tenants.org_id, None),                # org but no active company
            (other_org, tenants.a.company_id)):    # right company, wrong org
        _switch_to(db, set_tenant, org_id, company_id)
        for table in TENANT_TABLES:
            assert _rows(db, table) == [], (table, org_id, company_id)


# --- table level: writes ------------------------------------------------------
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_cannot_insert_a_row_for_another_company(db, tenants, table):
    tenants.use(tenants.a.company_id)
    row = _rows(db, table)[0]

    tenants.use(tenants.b.company_id)
    with _rejected_by_rls(db):
        db.execute(text(
            f"INSERT INTO {table} SELECT * FROM jsonb_populate_record("
            f"NULL::{table}, CAST(:row AS jsonb) "
            f"|| jsonb_build_object('id', gen_random_uuid()))"),
            {"row": json.dumps(row)})


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_cannot_update_or_delete_another_companys_rows(db, tenants, table):
    a = tenants.a.company_id
    update = text(f"UPDATE {table} SET company_id = company_id "
                  f"WHERE company_id = :c")
    delete = text(f"DELETE FROM {table} WHERE company_id = :c")
    tenants.use(a)
    before = _rows(db, table)

    tenants.use(tenants.b.company_id)
    assert db.execute(update, {"c": a}).rowcount == 0
    assert db.execute(delete, {"c": a}).rowcount == 0

    tenants.use(a)
    assert _rows(db, table) == before
    if table not in _IMMUTABLE:        # positive control: the owner can match
        with _savepoint(db):
            assert db.execute(update, {"c": a}).rowcount == len(before)
    else:                              # ...but the journal is immutable (C2.5)
        with _savepoint(db):
            with pytest.raises(DBAPIError, match="(?i)immutable"):
                db.execute(update, {"c": a})


@pytest.mark.parametrize(
    "table", [t for t in TENANT_TABLES if t not in _IMMUTABLE])
def test_cannot_move_own_rows_into_another_company(db, tenants, table):
    tenants.use(tenants.b.company_id)
    with _rejected_by_rls(db):
        db.execute(text(f"UPDATE {table} SET company_id = :a"),
                   {"a": tenants.a.company_id})


# --- engine paths: every read, with the other company's ids ------------------
def test_repository_reads_cannot_reach_another_company(db, tenants):
    a = tenants.a
    cid = a.company_id
    tenants.use(tenants.b.company_id)

    fys, prds = repo.SqlFinancialYearRepo(db), repo.SqlFinancialPeriodRepo(db)
    groups, ledgers = repo.SqlAccountGroupRepo(db), repo.SqlLedgerRepo(db)
    parties, vtypes = repo.SqlPartyRepo(db), repo.SqlVoucherTypeRepo(db)
    vrepo, entries = repo.SqlVoucherRepo(db), repo.SqlLedgerEntryRepo(db)
    audit = repo.SqlAuditLogRepo(db)
    docs = repo.SqlDocumentRepo(db)

    for found in (
            docs.get(a.document_id), docs.get_for_update(a.document_id),
            docs.find_by_content_for_upload(
                cid, content_sha256=_SHA, kind="invoice"),
            fys.get(a.fy.id), fys.find_by_label(cid, a.fy.label),
            prds.get(a.period.id), prds.find(a.fy.id, 1),
            groups.get(a.group.id), groups.find_by_name(cid, a.group.name),
            ledgers.get(a.control.id), ledgers.find_by_name(cid, _PARTY),
            ledgers.find_by_code(cid, coa.CODE_ROUND_OFF),
            parties.get(a.party_id), parties.find_by_name(cid, _PARTY),
            vtypes.get(a.journal_type.id), vtypes.find_by_code(cid, "JOURNAL"),
            vrepo.get(a.posted.id), vrepo.get(a.draft.id),
            vrepo.find_by_source_document(
                company_id=cid, source="extraction",
                source_document_id=a.document_id, source_item_key=0,
                voucher_type_id=a.posted.voucher_type_id)):
        assert found is None

    for listed in (
            docs.list_for_company(cid),
            fys.list_for_company(cid), prds.list_for_fy(a.fy.id),
            groups.list_for_company(cid), ledgers.list_for_company(cid),
            parties.list_for_company(cid), vtypes.list_for_company(cid),
            vrepo.list_for_company(cid), entries.list_for_company(cid),
            entries.list_for_voucher(a.posted.id),
            entries.list_for_ledger(a.control.id, fy_id=a.fy.id),
            entries.ledger_balances(a.fy.id), audit.list_for_company(cid),
            fys.find_for_date(cid, _DATE),
            vrepo.list_for_source_document(
                company_id=cid, source_document_id=a.document_id),
            audit.list_for_company(cid, entity_id=a.posted.id)):
        assert listed == []


def test_reports_never_include_another_companys_figures(db, tenants):
    a, b = tenants.a, tenants.b
    tenants.use(b.company_id)

    foreign = trial_balance.trial_balance(fy_id=a.fy.id, **_tb_repos(db))
    assert foreign.lines == [] and foreign.total_debit == Decimal("0.00")
    with pytest.raises(LookupError):
        trial_balance.ledger_view(ledger_id=a.control.id, **_tb_repos(db))

    # B's own report is exactly B's one invoice — A's identical one never adds in
    own = trial_balance.trial_balance(fy_id=b.fy.id, **_tb_repos(db))
    assert own.total_debit == own.total_credit == Decimal("1680.00")  # + the stocked purchase (0012)
    assert b.control.id in {ln.ledger_id for ln in own.lines}
    assert a.control.id not in {ln.ledger_id for ln in own.lines}


def test_identical_data_stays_separate_per_company(tenants):
    """Same party name, invoice and voucher series in both companies: the bridge
    creates B's own party + control ledger instead of finding A's, and each
    company's numbering starts at 1."""
    a, b = tenants.a, tenants.b
    assert a.party_id != b.party_id
    assert a.control.id != b.control.id
    assert a.posted.number == b.posted.number == "P0001"


# --- engine paths: every write, with the other company's ids -----------------
def _expect(db, error, call):
    with _savepoint(db):
        with pytest.raises(error):
            call()


def test_engine_services_cannot_act_on_another_company(db, tenants):
    a, b = tenants.a, tenants.b
    tenants.use(a.company_id)
    before = _snapshot(db)

    tenants.use(b.company_id)
    ports = h.posting_ports(db)
    vrepo = repo.SqlVoucherRepo(db)
    fys, prds = repo.SqlFinancialYearRepo(db), repo.SqlFinancialPeriodRepo(db)
    groups = repo.SqlAccountGroupRepo(db)
    audit = repo.SqlAuditLogRepo(db)
    docs = repo.SqlDocumentRepo(db)

    # draft tier
    _expect(db, LookupError, lambda: vouchers.edit_draft(
        vrepo, a.draft.id, ledger_repo=repo.SqlLedgerRepo(db),
        narration="x", lines=b.lines))
    _expect(db, LookupError, lambda: vouchers.delete_draft(vrepo, a.draft.id))
    _expect(db, LookupError, lambda: vouchers.draft_balance(vrepo, a.draft.id))
    # post / cancel / reverse
    _expect(db, LookupError, lambda: h.post(db, a.draft.id, audit_repo=audit))
    _expect(db, LookupError, lambda: corrections.cancel_voucher(
        ports=ports, voucher_id=a.posted.id, reason="x", audit_repo=audit))
    _expect(db, LookupError, lambda: corrections.reverse_voucher(
        ports=ports, voucher_id=a.posted.id, reversal_date=_DATE, reason="x",
        audit_repo=audit))
    # period control + FY close, including pairing own FY with a foreign one
    _expect(db, periods.PeriodError, lambda: periods.lock_period(
        fy_repo=fys, period_repo=prds, fy_id=a.fy.id, month=1,
        audit_repo=audit))
    _expect(db, periods.PeriodError, lambda: periods.unlock_period(
        fy_repo=fys, period_repo=prds, fy_id=a.fy.id, month=1,
        audit_repo=audit))
    for prior, new in ((a.fy.id, b.fy.id), (b.fy.id, a.fy.id)):
        _expect(db, fy_close.FinancialYearNotFound,
                lambda: fy_close.close_financial_year(
                    ports=ports, group_repo=groups, prior_fy_id=prior,
                    new_fy_id=new, audit_repo=audit))
    _expect(db, fy_close.FinancialYearNotFound,
            lambda: fy_close.lock_financial_year(
                ports=ports, fy_id=a.fy.id, audit_repo=audit))
    _expect(db, fy_close.FinancialYearNotFound,
            lambda: fy_close.regenerate_opening_balance(
                ports=ports, group_repo=groups, prior_fy_id=a.fy.id,
                new_fy_id=b.fy.id, audit_repo=audit))
    # bridge + nominal resolver aimed at A
    _expect(db, bridge.BridgeError,
            lambda: extraction_bridge.extraction_to_draft(
                invoice=_invoice(), org_id=tenants.org_id,
                company_id=a.company_id, fy_id=a.fy.id,
                source_document_id=a.document_id, source_item_key=0,
                **_bridge_repos(db)))
    _expect(db, LookupError, lambda: masters_seed.resolve_purchase_nominal(
        org_id=tenants.org_id, company_id=a.company_id, rate=18.0,
        groups=groups, ledgers=repo.SqlLedgerRepo(db)))

    # repository mutators addressed by id
    for call in (
            lambda: vrepo.replace_lines(a.draft.id, b.lines),
            lambda: vrepo.update_header(a.draft.id, narration="x"),
            lambda: vrepo.set_number(a.draft.id, "HACK"),
            lambda: vrepo.set_reverses_link(a.posted.id, b.posted.id),
            lambda: fys.set_status(a.fy.id, "locked"),
            lambda: prds.set_status(a.period.id, status="locked"),
            lambda: docs.set_storage_ref(a.document_id, "local:hack"),
            lambda: docs.update_extraction(
                a.document_id, extraction_json={}, status="failed")):
        _expect(db, LookupError, call)
    with _savepoint(db):
        assert docs.transition_status(
            a.document_id, status="failed",
            allowed_from=["extracted", "bridged"]) == 0
        assert vrepo.delete(a.draft.id) is False
        assert vrepo.mark_posted(
            a.draft.id, posted_by=None, posted_at=_NOW) == 0
        assert vrepo.mark_cancelled(
            a.posted.id, cancelled_by_voucher_id=b.posted.id) == 0
        assert vrepo.claim_reversal(
            a.posted.id, reversal_voucher_id=b.posted.id) is False

    tenants.use(a.company_id)
    assert _snapshot(db) == before


def test_engine_writes_stamped_with_another_company_are_rejected(db, tenants):
    """Every engine insert path, handed company A's id while the context is B."""
    a = tenants.a
    tenants.use(a.company_id)
    before = _snapshot(db)
    tenants.use(tenants.b.company_id)
    owner = dict(org_id=tenants.org_id, company_id=a.company_id)

    writes = {
        "document": lambda: repo.SqlDocumentRepo(db).create(
            filename="forged.pdf", content_sha256=_SHA, byte_size=1,
            content_type="application/pdf", **owner),
        "seed": lambda: masters_seed.seed_company_masters(
            groups=repo.SqlAccountGroupRepo(db),
            ledgers=repo.SqlLedgerRepo(db),
            voucher_types=repo.SqlVoucherTypeRepo(db), **owner),
        "account_group": lambda: repo.SqlAccountGroupRepo(db).create(
            name="Forged", nature="asset", **owner),
        "ledger": lambda: repo.SqlLedgerRepo(db).create(
            account_group_id=a.group.id, name="Forged", **owner),
        "party": lambda: repo.SqlPartyRepo(db).create(name="Forged", **owner),
        "voucher_type": lambda: repo.SqlVoucherTypeRepo(db).create(
            name="Forged", code="FORGED", nature="journal", **owner),
        "financial_year": lambda: periods.create_financial_year(
            fy_repo=repo.SqlFinancialYearRepo(db),
            period_repo=repo.SqlFinancialPeriodRepo(db),
            start_date=h.NEXT_START, end_date=h.NEXT_END, label=h.NEXT_LABEL,
            **owner),
        "period": lambda: repo.SqlFinancialPeriodRepo(db).ensure(
            fy_id=a.fy.id, month=1, **owner),
        # Straight at the repo INSERT: the service now refuses a foreign ref
        # before the write (see test_draft_referencing_another_companys_master_is_refused),
        # so this entry asserts the vouchers-table RLS backstop itself.
        "draft": lambda: repo.SqlVoucherRepo(db).create_draft(
            fy_id=a.fy.id, voucher_type_id=a.journal_type.id,
            date=_DATE, lines=a.lines, **owner),
        "number": lambda: repo.SqlNumberingRepo(db).next_number(
            voucher_type_id=a.journal_type.id, fy_id=a.fy.id, prefix="J",
            width=4, **owner),
        "ledger_entry": lambda: repo.SqlLedgerEntryRepo(db).add_entries(
            fy_id=a.fy.id, voucher_id=a.draft.id, posted_by=None,
            posted_at=_NOW, entries=[LedgerEntryInput(
                ledger_id=a.control.id, line_no=1, entry_date=_DATE,
                debit=Decimal("1.00"), credit=Decimal("0.00"),
                period_id=a.period.id)], **owner),
        "audit_log": lambda: repo.SqlAuditLogRepo(db).record(
            actor_user_id=None, entity_type="voucher", entity_id=a.posted.id,
            action="voucher.post", **owner),
    }
    for write in writes.values():
        with _rejected_by_rls(db):
            write()

    tenants.use(a.company_id)
    assert _snapshot(db) == before


@pytest.mark.parametrize("foreign", ["ledger", "financial_year",
                                     "voucher_type"])
def test_draft_referencing_another_companys_master_is_refused(
        db, tenants, foreign):
    """Postgres FK checks bypass RLS, so a draft of B's that names one of A's
    master ids could once be *stored* as B's row — only the posting path refused
    it. The draft tier now runs the same RLS-scoped lookup and rejects the
    reference at save time, so nothing is written for either company
    (``CrossCompanyReference``)."""
    a, b = tenants.a, tenants.b
    tenants.use(a.company_id)
    before = _snapshot(db)

    tenants.use(b.company_id)
    lines = list(b.lines)
    if foreign == "ledger":
        lines[0] = DraftLineInput(ledger_id=a.control.id,
                                  debit=Decimal("100.00"))
    with _savepoint(db):
        with pytest.raises(vouchers.CrossCompanyReference):
            h.make_draft(
                db, tenants.org_id, b.company_id,
                a.fy.id if foreign == "financial_year" else b.fy.id,
                a.journal_type.id if foreign == "voucher_type"
                else b.journal_type.id,
                date=_DATE, lines=lines)

    tenants.use(a.company_id)
    assert _snapshot(db) == before


# --- engine paths: the HTTP surface ------------------------------------------
def test_every_engine_route_refuses_another_companys_ids(client):
    org_id, company_a = _org_company(client)
    fy_a = _create_fy(client)
    led_a = _ledgers_by_code(client)
    body = _balanced_draft_body(fy_a, _journal_type(client), led_a)
    posted = client.post("/api/v1/vouchers", json=body).json()["voucher"]["id"]
    assert client.post(f"/api/v1/vouchers/{posted}/post").status_code == 200
    draft = client.post("/api/v1/vouchers", json=body).json()["voucher"]["id"]
    ledger_a = led_a[coa.CODE_SUNDRY_DEBTORS]

    def a_state():
        return (
            client.get("/api/v1/vouchers").json(),
            client.get("/api/v1/trial-balance",
                       params={"fy_id": fy_a}).json(),
            client.get(f"/api/v1/ledgers/{ledger_a}/entries").json())

    before = a_state()

    # creating a second company makes it the active one
    r = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Co B", "gstin": "29ABCDE1234F2ZV"})
    company_b = r.json()["company"]["id"]
    fy_b = _create_fy(client)

    # reads
    assert client.get("/api/v1/vouchers").json()["vouchers"] == []
    own_ids = {x["id"] for x in
               client.get("/api/v1/ledgers").json()["ledgers"]}
    assert own_ids and not own_ids & set(led_a.values())
    own_types = client.get("/api/v1/voucher-types").json()["voucher_types"]
    assert body["voucher_type_id"] not in {x["id"] for x in own_types}
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy_a})
    assert tb.status_code == 200 and tb.json()["trial_balance"]["lines"] == []

    # every id-addressed route
    reason = {"reason": "x"}
    reason_long = {"reason": "cross-company probe"}
    for method, path, payload, expected in (
            ("GET", f"vouchers/{posted}", None, 404),
            ("PUT", f"vouchers/{draft}", {"narration": "x"}, 404),
            ("DELETE", f"vouchers/{draft}", None, 404),
            ("POST", f"vouchers/{draft}/post", None, 404),
            ("POST", f"vouchers/{posted}/cancel", reason, 404),
            ("POST", f"vouchers/{posted}/reverse",
             {"reversal_date": "2026-05-02", **reason}, 404),
            ("GET", f"ledgers/{ledger_a}/entries", None, 404),
            ("POST", f"financial-years/{fy_a}/periods/1/lock", reason, 404),
            ("POST", f"financial-years/{fy_a}/periods/1/unlock", reason, 409),
            ("POST", f"financial-years/{fy_a}/close",
             {"new_fy_id": fy_b}, 404),
            ("POST", f"financial-years/{fy_b}/close",
             {"new_fy_id": fy_a}, 404),
            ("POST", f"financial-years/{fy_a}/lock",
             {"confirm_label": "FY 2026-27", **reason_long}, 404),
            ("POST", f"financial-years/{fy_a}/regenerate-opening",
             {"new_fy_id": fy_b, **reason_long}, 404),
            ("POST", f"financial-years/{fy_b}/regenerate-opening",
             {"new_fy_id": fy_a, **reason_long}, 404),
            # plan 0010 K6 / K7 / K8
            ("GET", f"financial-years/{fy_a}/periods", None, 404),
            ("GET", f"financial-years/{fy_a}/opening-balances", None, 404),
            ("PUT", f"financial-years/{fy_a}/opening-balances",
             {"lines": []}, 404)):
        got = client.request(method, f"/api/v1/{path}", json=payload)
        assert got.status_code == expected, (method, path, got.text)

    # back to A: nothing moved
    assert company_b != company_a
    r = client.post("/api/v1/session/active-company",
                    json={"company_id": company_a})
    assert r.status_code == 200, r.text
    assert a_state() == before


# --- plan 0005 D4.2: the routes it added, and the stored originals -----------
# Here the caller is a user who belongs to company A only. They hold every
# permission those routes need *in A*, so the tenant boundary is the only thing
# between them and company B's ids.
_WHY = "cross-company probe"
_B_SUPPLIER = "Bravo Confidential Traders"

# (probe, method, path, body). {b_*} are company B's ids, {a_*} company A's.
_PROBES = {
    "read-document": ("GET", "documents/{b_doc}", None),
    "read-original": ("GET", "documents/{b_doc}/original", None),
    "save-review": ("PUT", "documents/{b_doc}/extraction",
                    {"invoices": [{"party_name": "Hijacked"}]}),
    "bridge": ("POST", "documents/{b_doc}/bridge", None),
    # plan 0008 BE2: B's extracted doc isn't re-queueable for its owner either
    # (409), so only the cross-company 404 is probed for re-queue
    "discard": ("DELETE", "documents/{b_doc}", None),
    "requeue": ("POST", "documents/{b_doc}/requeue", None),
    "stock-item-from-line": (
        "POST", "documents/{b_doc}/invoices/0/items/0/stock-item",
        {"description_key": "widget", "party_scoped": False}),
    "fy-lock": ("POST", "financial-years/{b_prior}/lock",
                {"confirm_label": "FY 2026-27", "reason": _WHY}),
    "regenerate": ("POST", "financial-years/{b_prior}/regenerate-opening",
                   {"new_fy_id": "{b_new}", "reason": _WHY}),
    "regenerate-foreign-prior": (
        "POST", "financial-years/{b_prior}/regenerate-opening",
        {"new_fy_id": "{a_new}", "reason": _WHY}),
    "regenerate-foreign-target": (
        "POST", "financial-years/{a_prior}/regenerate-opening",
        {"new_fy_id": "{b_new}", "reason": _WHY}),
}
# probes naming only B's ids: B's own user must get 200 from the same request
_OWNER_CAN = {"read-document": 200, "save-review": 200, "bridge": 200,
              "discard": 204, "fy-lock": 200, "regenerate": 200}


def _activate(client, company_id):
    return client.post("/api/v1/session/active-company",
                       json={"company_id": company_id})


def _closed_books(client, supplier):
    """In the active company: a closed prior year with April re-opened and a late
    adjustment (so regenerating its opening would change the books), the next
    year, and an extracted, unbridged document dated in that next year."""
    prior = _create_fy(client)
    assert _post(client, _draft(client, prior)).status_code == 200
    new = _next_fy(client)
    assert _close(client, prior, new).status_code == 200
    assert _unlock_april(client, prior).status_code == 200
    assert _post(client, _draft(client, prior, "100.00")).status_code == 200
    doc = _document(client, _reading(supplier, day="2027-04-10"))
    return {"prior": prior, "new": new, "doc": doc}


@pytest.fixture()
def two_books(client, engine):
    org_id, a_id, b_id = _org_two_companies(client)
    assert _activate(client, a_id).status_code == 200
    a = _closed_books(client, "Alpha Traders")
    assert _activate(client, b_id).status_code == 200
    b = _closed_books(client, _B_SUPPLIER)
    r = client.post(f"/api/v1/orgs/{org_id}/invitations", json={
        "email": "ca@x.com",
        "grants": [{"company_id": a_id, "role": "ca_professional"}]})
    assert r.status_code in (200, 201), r.text
    a_user = _new_client(client)
    _signin(a_user, "ca-a", "ca@x.com")
    assert _activate(a_user, a_id).status_code == 200
    assert _activate(a_user, b_id).status_code in (403, 404)

    def state():
        """Every tenant row of both companies, plus every stored original."""
        out = {}
        for company_id in (a_id, b_id):
            with make_session_factory(engine)() as s, s.begin():
                set_rls_context(s, org_id, company_id)
                for table in TENANT_TABLES:
                    # filtered by hand, so it stays right with RLS switched off
                    out[company_id, table] = s.execute(text(
                        f"SELECT to_jsonb(t) FROM {table} t "
                        f"WHERE company_id = :c ORDER BY t.id"),
                        {"c": company_id}).scalars().all()
        out["blobs"] = {str(p): p.read_bytes()
                        for p in client.blob_root.rglob("*") if p.is_file()}
        return out

    ids = {**{f"a_{k}": v for k, v in a.items()},
           **{f"b_{k}": v for k, v in b.items()}}
    return SimpleNamespace(org=org_id, a_id=a_id, b_id=b_id, ids=ids,
                           a_user=a_user, owner=client, state=state)


def _send(client, probe, ids):
    method, path, body = _PROBES[probe]
    if body is not None:
        body = {k: v.format(**ids) if isinstance(v, str) else v
                for k, v in body.items()}
    return client.request(method, f"/api/v1/{path.format(**ids)}", json=body)


@pytest.mark.parametrize("probe", _PROBES)
def test_a_new_route_refuses_another_companys_ids(two_books, probe):
    before = two_books.state()
    r = _send(two_books.a_user, probe, two_books.ids)
    assert r.status_code == 404, r.text
    assert _B_SUPPLIER not in r.text
    assert two_books.state() == before

    if probe in _OWNER_CAN:     # positive control: only the tenant was wrong
        assert _activate(two_books.owner,
                         two_books.b_id).status_code == 200
        r = _send(two_books.owner, probe, two_books.ids)
        assert r.status_code == _OWNER_CAN[probe], r.text
        if probe != "read-document":
            assert two_books.state() != before


def test_every_id_addressed_document_and_year_route_is_covered(client):
    """A new route taking a document or financial-year id must be added to the
    probes above, or to ``test_every_engine_route_refuses_another_companys_ids``."""
    found = {(method, route.path.removeprefix("/api/v1/"))
             for route in client.app.routes if isinstance(route, APIRoute)
             if "{document_id}" in route.path or "{fy_id}" in route.path
             for method in route.methods}

    def generic(path):
        return (path.replace("{b_doc}", "{document_id}")
                .replace("/invoices/0/items/0",
                         "/invoices/{invoice_index}/items/{line_index}")
                .replace("{b_prior}", "{fy_id}")
                .replace("{a_prior}", "{fy_id}"))

    covered = {(method, generic(path)) for method, path, _ in _PROBES.values()}
    covered |= {("POST", "financial-years/{fy_id}/close"),
                ("POST", "financial-years/{fy_id}/periods/{month}/lock"),
                ("POST", "financial-years/{fy_id}/periods/{month}/unlock"),
                # plan 0010 — probed in the company-switch test above
                ("GET", "financial-years/{fy_id}/periods"),
                ("GET", "financial-years/{fy_id}/opening-balances"),
                ("PUT", "financial-years/{fy_id}/opening-balances"),
                # plan 0023: cross-tenant by design, platform admins only —
                # the tenant mismatch cases are in test_admin_jobs
                ("POST", "admin/documents/{document_id}/requeue")}
    assert found == covered


class _RecordingBlobs:
    def __init__(self, inner):
        self.inner, self.reads = inner, []

    def get(self, ref, **tenant):
        self.reads.append(ref)
        return self.inner.get(ref, **tenant)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def _document_row(engine, org_id, company_id, document_id):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org_id, company_id)
        return repo.SqlDocumentRepo(s).get(uuid.UUID(document_id))


def test_no_route_reads_another_companys_original_or_takes_a_ref(
        two_books, engine):
    ids, a_user = two_books.ids, two_books.a_user
    b_ref = _document_row(engine, two_books.org, two_books.b_id,
                          ids["b_doc"]).storage_ref
    a_ref = _document_row(engine, two_books.org, two_books.a_id,
                          ids["a_doc"]).storage_ref
    spy = _RecordingBlobs(deps.get_blob_storage())
    a_user.app.dependency_overrides[deps.get_blob_storage] = lambda: spy

    listed = a_user.get("/api/v1/documents")
    assert [d["id"] for d in listed.json()["documents"]] == [ids["a_doc"]]
    # a ref smuggled into a review is ignored, not adopted
    smuggled = a_user.put(
        f"/api/v1/documents/{ids['a_doc']}/extraction",
        json={"storage_ref": b_ref, "content_sha256": "0" * 64,
              "invoices": [{"storage_ref": b_ref}]})
    assert smuggled.status_code == 200, smuggled.text
    after = _document_row(engine, two_books.org, two_books.a_id, ids["a_doc"])
    assert after.storage_ref == a_ref and after.content_sha256 != "0" * 64

    responses = [listed, smuggled,
                 a_user.get(f"/api/v1/documents/{ids['a_doc']}"),
                 a_user.post(f"/api/v1/documents/{ids['a_doc']}/bridge")]
    for probe in ("read-document", "save-review", "bridge"):
        refused = _send(a_user, probe, ids)
        assert refused.status_code == 404, refused.text
        responses.append(refused)

    # none of these reads a file. The one route that serves originals,
    # /originals/{token}, takes no id or ref and no session: only a link signed
    # by /documents/{id}/original (RLS-checked; probed by "read-original").
    assert spy.reads == []
    for r in responses:
        assert "storage_ref" not in r.text and b_ref not in r.text
    # and no operation in the API accepts or returns one
    assert "storage_ref" not in a_user.get("/openapi.json").text


def test_a_forged_ref_is_refused_by_the_blob_layer(two_books, engine):
    """Even if A's row came to hold B's ref, reading A's document must not
    return B's bytes: the adapter checks the ref against the caller's tenant."""
    ids = two_books.ids
    org = uuid.UUID(two_books.org)
    a, b = uuid.UUID(two_books.a_id), uuid.UUID(two_books.b_id)
    b_ref = _document_row(engine, org, b, ids["b_doc"]).storage_ref
    blobs = deps.get_blob_storage()
    b_key = b_ref.partition(":")[2]

    def read_as_a(ref):
        with make_session_factory(engine)() as s:
            with s.begin() as txn:
                set_rls_context(s, org, a)
                docs = repo.SqlDocumentRepo(s)
                docs.set_storage_ref(uuid.UUID(ids["a_doc"]), ref)
                try:
                    return document_storage.read_original(
                        docs, blobs, uuid.UUID(ids["a_doc"]),
                        org_id=org, company_id=a)
                finally:
                    txn.rollback()

    # the owner can read it, so the refusals below are about the caller
    assert blobs.get(b_ref, org_id=org, company_id=b).startswith(b"%PDF")
    for forged in (
            b_ref,
            f"local:org/{org}/company/{a}/../{b}/"
            f"{b_key.split(f'company/{b}/')[1]}",
            f"local:org/{org}/company/{a}/%2e%2e/{b}/x.pdf",
            f"local:/{blobs._root}/{b_key}",
            f"file:{b_key}"):
        with pytest.raises(BlobAccessDenied):
            read_as_a(forged)


# --- plan 0023: the platform admin routes are guarded ------------------------
def test_admin_routes_are_guarded_and_never_address_tenant_data(client):
    """Each route sits behind ``require_platform_admin``, none uses the
    session's ``tenant_context`` and none takes a year id. Only the manual
    re-queue addresses a document, under the RLS context of the tenant it
    names (``test_admin_jobs`` checks a wrong tenant is a 404)."""
    from app.api.security import require_platform_admin, tenant_context

    def calls(dependant):
        for sub in dependant.dependencies:
            yield sub.call
            yield from calls(sub)

    admin = [r for r in client.app.routes
             if isinstance(r, APIRoute) and r.path.startswith("/api/v1/admin")]
    assert admin
    for route in admin:
        used = set(calls(route.dependant))
        assert require_platform_admin in used, route.path
        assert tenant_context not in used, route.path
        if route.path != "/api/v1/admin/documents/{document_id}/requeue":
            assert "{document_id}" not in route.path
        assert "{fy_id}" not in route.path
