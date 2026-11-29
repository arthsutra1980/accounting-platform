"""Shared setup for the Phase C3 tests (period control, corrections, FY close).

A small tenant factory on top of the ``db`` fixture: an org + two companies, a
seeded chart of accounts, and financial years created **with their 12 open
periods** (``periods.create_financial_year`` — the FY-create path C3.1 wires).
Posting / correction / close flows all run inside the test's single rolled-back
transaction, exactly as the C2 tests do.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.voucher_repo import DraftLineInput
from app.services import corrections, masters_seed, periods, posting, vouchers

FY_START = dt.date(2026, 4, 1)
FY_END = dt.date(2027, 3, 31)
FY_LABEL = "2026-27"
NEXT_START = dt.date(2027, 4, 1)
NEXT_END = dt.date(2028, 3, 31)
NEXT_LABEL = "2027-28"


def two_companies(db):
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="C3 Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def seed_masters(db, org_id, company_id):
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id,
        groups=repo.SqlAccountGroupRepo(db), ledgers=repo.SqlLedgerRepo(db),
        voucher_types=repo.SqlVoucherTypeRepo(db))


def make_fy(db, org_id, company_id, *, start=FY_START, end=FY_END,
            label=FY_LABEL):
    """A financial year created through the C3.1 FY-create path (12 open
    periods seeded)."""
    return periods.create_financial_year(
        fy_repo=repo.SqlFinancialYearRepo(db),
        period_repo=repo.SqlFinancialPeriodRepo(db), org_id=org_id,
        company_id=company_id, start_date=start, end_date=end, label=label)


def ledgers_by_code(db, company_id, *codes):
    led = repo.SqlLedgerRepo(db)
    return {c: led.find_by_code(company_id, c).id for c in codes}


def posting_kwargs(db):
    return dict(
        voucher_repo=repo.SqlVoucherRepo(db),
        numbering_repo=repo.SqlNumberingRepo(db),
        entry_repo=repo.SqlLedgerEntryRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db),
        period_repo=repo.SqlFinancialPeriodRepo(db))


def posting_ports(db):
    return corrections.PostingPorts(**posting_kwargs(db))


def make_draft(db, org_id, company_id, fy_id, vtype_id, *, date, lines,
               narration=None):
    return vouchers.create_draft(
        repo.SqlVoucherRepo(db), org_id=org_id, company_id=company_id,
        fy_id=fy_id, voucher_type_id=vtype_id, date=date, lines=lines,
        ledger_repo=repo.SqlLedgerRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        narration=narration)


def post(db, voucher_id, **extra):
    return posting.post_voucher(voucher_id=voucher_id, **posting_kwargs(db),
                                **extra)


def balanced_lines(led, dr_code, cr_code, amount="100.00"):
    return [DraftLineInput(ledger_id=led[dr_code], debit=Decimal(amount)),
            DraftLineInput(ledger_id=led[cr_code], credit=Decimal(amount))]
