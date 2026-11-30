"""Phase C1 — vouchers + draft lines. One test per C1 ``_accept:`` criterion,
against Postgres under the request RLS context (``set_tenant``). The ``db``
fixture rolls everything back.

Covered:
  * C1.1 — the idempotency unique key ``(company, source, source_document_id,
    voucher_type)`` is enforced; RLS blocks cross-company reads. (Migration
    up/down is proven on a throwaway DB in ``test_vouchers_migration``.)
  * C1.2 — create/edit/delete a draft with lines; a draft writes NO
    ``ledger_entries`` (the table does not even exist yet); deleting a draft
    removes its lines; a posted voucher cannot be edited/deleted.
  * C1.3 — the Dr-XOR-Cr CHECK rejects a both-or-neither line (at the service and
    at the DB).
  * C1.4 — the draft balance helper returns 0 when balanced, the signed delta
    otherwise.
"""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput, DuplicateVoucherSource
from app.services import masters_seed, vouchers

_DATE = dt.date(2026, 4, 10)


def _two_companies(db):
    """One org, two companies (identity plane — no RLS). Returns (org, a, b)."""
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="Voucher Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def _fy(db, org_id, company_id):
    return repo.SqlFinancialYearRepo(db).create(
        org_id=org_id, company_id=company_id, start_date=dt.date(2026, 4, 1),
        end_date=dt.date(2027, 3, 31), label="2026-27")


def _tenant(db, org_id, company_id):
    """Seed masters + an FY under company's RLS context; return (fy, vtype,
    ledgers-by-code) plus the voucher repo."""
    groups = repo.SqlAccountGroupRepo(db)
    ledgers = repo.SqlLedgerRepo(db)
    vtypes = repo.SqlVoucherTypeRepo(db)
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id, groups=groups, ledgers=ledgers,
        voucher_types=vtypes)
    fy = _fy(db, org_id, company_id)
    journal = vtypes.find_by_code(company_id, "JOURNAL")
    led = {c: ledgers.find_by_code(company_id, c).id
           for c in (coa.CODE_SUNDRY_DEBTORS, coa.CODE_ROUND_OFF,
                     coa.CODE_OUTPUT_CGST)}
    return fy, journal, led, repo.SqlVoucherRepo(db)


def _balanced_lines(led):
    """A balanced 100.00 Dr / 100.00 Cr pair."""
    return [
        DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal("100.00")),
        DraftLineInput(ledger_id=led[coa.CODE_OUTPUT_CGST], credit=Decimal("100.00")),
    ]


# --- C1.2: a draft is created with lines and touches NO ledger ---------------
def test_create_draft_has_lines_and_no_ledger(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)

    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, narration="opening test",
        lines=_balanced_lines(led))

    assert v.status == "draft"
    assert v.number is None               # no gapless number until POST (C2)
    assert v.posted_at is None and v.posted_by is None
    assert v.source == "manual" and v.source_document_id is None
    assert [ln.line_no for ln in v.lines] == [1, 2]
    assert v.lines[0].debit == Decimal("100.00")
    assert v.lines[1].credit == Decimal("100.00")

    # drafts write no ledger_entries (the immutable journal is POST-only, C2).
    assert inspect(db.get_bind()).has_table("ledger_entries")  # exists since C2
    entry_count = db.execute(
        text("SELECT count(*) FROM ledger_entries WHERE voucher_id=:i"),
        {"i": v.id}).scalar()
    assert entry_count == 0


# --- C1.2: editing a draft; a posted voucher is immutable --------------------
def test_edit_draft_replaces_lines_and_header(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))

    new_lines = [
        DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal("250.00")),
        DraftLineInput(ledger_id=led[coa.CODE_ROUND_OFF], credit=Decimal("250.00")),
    ]
    edited = vouchers.edit_draft(
        vrepo, v.id, date=dt.date(2026, 4, 12), narration="edited",
        lines=new_lines)

    assert edited.date == dt.date(2026, 4, 12)
    assert edited.narration == "edited"
    assert [ln.line_no for ln in edited.lines] == [1, 2]  # re-numbered from 1
    assert edited.lines[0].debit == Decimal("250.00")
    assert {ln.ledger_id for ln in edited.lines} == {
        led[coa.CODE_SUNDRY_DEBTORS], led[coa.CODE_ROUND_OFF]}


def test_posted_voucher_cannot_be_edited_or_deleted(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))
    # simulate a POST (C2 is not built; flip status directly for this guard test)
    db.execute(text("UPDATE vouchers SET status='posted' WHERE id=:i"),
               {"i": v.id})

    with pytest.raises(vouchers.VoucherNotDraft):
        vouchers.edit_draft(vrepo, v.id, narration="nope")
    with pytest.raises(vouchers.VoucherNotDraft):
        vouchers.delete_draft(vrepo, v.id)


# --- C1.2: deleting a draft removes its lines --------------------------------
def test_delete_draft_removes_lines(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))

    vouchers.delete_draft(vrepo, v.id)

    assert vrepo.get(v.id) is None
    # no orphan lines remain for the deleted voucher
    remaining = db.execute(
        text("SELECT count(*) FROM voucher_lines WHERE voucher_id=:i"),
        {"i": v.id}).scalar()
    assert remaining == 0


# --- C1.3: the Dr-XOR-Cr rule rejects a both/neither line --------------------
def test_dr_xor_cr_rejected_at_service(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)

    both = [DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS],
                           debit=Decimal("10.00"), credit=Decimal("10.00"))]
    with pytest.raises(vouchers.VoucherValidationError):
        vouchers.create_draft(vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
                              voucher_type_id=jrnl.id, date=_DATE, lines=both)

    neither = [DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS])]  # both 0
    with pytest.raises(vouchers.VoucherValidationError):
        vouchers.create_draft(vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
                              voucher_type_id=jrnl.id, date=_DATE, lines=neither)


def test_dr_xor_cr_check_enforced_at_db(db, set_tenant):
    """The CHECK is the structural backstop even if the service is bypassed."""
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))

    with pytest.raises(IntegrityError):
        db.execute(text(
            "INSERT INTO voucher_lines "
            "(org_id, company_id, voucher_id, ledger_id, line_no, debit, credit) "
            "VALUES (:o,:c,:v,:l,99,5,5)"),
            {"o": org_id, "c": a, "v": v.id,
             "l": led[coa.CODE_SUNDRY_DEBTORS]})


# --- C1.4: draft balance helper ----------------------------------------------
def test_draft_balance(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)

    balanced = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))
    assert vouchers.draft_balance(vrepo, balanced.id) == Decimal("0.00")

    skewed = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, narration="skewed",
        lines=[
            DraftLineInput(ledger_id=led[coa.CODE_SUNDRY_DEBTORS], debit=Decimal("100.00")),
            DraftLineInput(ledger_id=led[coa.CODE_OUTPUT_CGST], credit=Decimal("60.00")),
        ])
    # SUM(debit) - SUM(credit) = 100 - 60 = +40.00
    assert vouchers.draft_balance(vrepo, skewed.id) == Decimal("40.00")


# --- C1.1: the extraction idempotency unique key is enforced -----------------
def test_source_document_unique_key(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    docs = repo.SqlDocumentRepo(db)
    doc = docs.create(org_id=org_id, company_id=a, filename="inv.pdf")

    vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, source="extraction",
        source_document_id=doc.id, source_item_key=0,
        lines=_balanced_lines(led))

    # a second draft for the SAME (company, source, document, item, type) is
    # rejected
    with pytest.raises(DuplicateVoucherSource):
        vouchers.create_draft(
            vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
            voucher_type_id=jrnl.id, date=_DATE, source="extraction",
            source_document_id=doc.id, source_item_key=0,
            lines=_balanced_lines(led))

    # manual drafts (source_document_id NULL) are NOT deduped — NULLs distinct
    m1 = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))
    m2 = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))
    assert m1.id != m2.id

    # find_by_source_document resolves the deduped extraction draft
    found = vrepo.find_by_source_document(
        company_id=a, source="extraction", source_document_id=doc.id,
        source_item_key=0, voucher_type_id=jrnl.id)
    assert found is not None and found.source_document_id == doc.id


# --- C1.1: RLS blocks cross-company reads of vouchers + lines ----------------
def test_rls_blocks_cross_company_vouchers(db, set_tenant):
    org_id, a, b = _two_companies(db)
    set_tenant(org_id, a)
    fy, jrnl, led, vrepo = _tenant(db, org_id, a)
    v = vouchers.create_draft(
        vrepo, org_id=org_id, company_id=a, fy_id=fy.id,
        voucher_type_id=jrnl.id, date=_DATE, lines=_balanced_lines(led))

    # switch to company B: A's voucher + its lines are invisible
    set_tenant(org_id, b)
    assert vrepo.get(v.id) is None
    assert vrepo.list_for_company(a) == []
    line_count = db.execute(
        text("SELECT count(*) FROM voucher_lines WHERE voucher_id=:i"),
        {"i": v.id}).scalar()
    assert line_count == 0
