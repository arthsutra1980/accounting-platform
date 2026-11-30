"""Plan 0005 D1.1 — financial year by date, with typed outcomes, plus the
date-in-FY check in ``create_draft``."""
from __future__ import annotations

import datetime as dt

import pytest

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.services import fy_resolver as r
from app.services import vouchers

_LED = (coa.CODE_SUNDRY_DEBTORS, coa.CODE_OUTPUT_CGST)


@pytest.fixture()
def company(db, set_tenant):
    org_id, a, b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    return org_id, a, b


def _fys(db):
    return repo.SqlFinancialYearRepo(db)


def _two_years(db, org_id, a):
    return (h.make_fy(db, org_id, a),
            h.make_fy(db, org_id, a, start=h.NEXT_START, end=h.NEXT_END,
                      label=h.NEXT_LABEL))


@pytest.mark.parametrize("value,label", [
    ("2026-04-01", h.FY_LABEL),          # first day, inclusive
    ("2027-03-31", h.FY_LABEL),          # last day, inclusive
    ("2027-04-01", h.NEXT_LABEL),        # across the boundary
    (dt.date(2028, 3, 31), h.NEXT_LABEL),
    (dt.datetime(2026, 4, 10, 23, 59), h.FY_LABEL),
])
def test_resolves_inclusive_boundaries(db, company, value, label):
    org_id, a, _b = company
    _two_years(db, org_id, a)
    assert r.resolve_fy_for_date(_fys(db), a, value).label == label


@pytest.mark.parametrize("value", ["2026-03-31", "2028-04-01"])
def test_no_fy_is_never_replaced_by_another_year(db, company, value):
    org_id, a, _b = company
    _two_years(db, org_id, a)
    assert _fys(db).find_for_date(a, dt.date.fromisoformat(value)) == []
    with pytest.raises(r.NoFinancialYear) as exc:
        r.resolve_fy_for_date(_fys(db), a, value)
    assert exc.value.code == "NO_FY"


@pytest.mark.parametrize("status,error,code", [
    ("closed", r.FinancialYearClosed, "FY_CLOSED"),
    ("locked", r.FinancialYearLocked, "FY_LOCKED")])
def test_only_open_years_are_eligible(db, company, status, error, code):
    org_id, a, _b = company
    fy, _next = _two_years(db, org_id, a)
    _fys(db).set_status(fy.id, status)
    with pytest.raises(error) as exc:
        r.resolve_fy_for_date(_fys(db), a, "2026-04-10")
    assert exc.value.code == code


@pytest.mark.parametrize("other_status", ["open", "closed"])
def test_overlapping_years_are_ambiguous(db, company, other_status):
    org_id, a, _b = company
    h.make_fy(db, org_id, a)
    _fys(db).create(org_id=org_id, company_id=a,
                    start_date=dt.date(2027, 1, 1),
                    end_date=dt.date(2027, 12, 31), label="CY2027",
                    status=other_status)
    with pytest.raises(r.AmbiguousFinancialYear) as exc:
        r.resolve_fy_for_date(_fys(db), a, "2027-02-15")
    assert exc.value.code == "AMBIGUOUS"


@pytest.mark.parametrize("value", [
    None, "", "   ", "10/04/2026", "10-04-2026", "2026-02-30", "2026-13-01",
    "20260410", "2026-4-1", "2026-04-10T00:00:00", "2026-04-10 ", 20260410])
def test_bad_dates(db, company, value):
    _org_id, a, _b = company
    with pytest.raises(r.BadDate) as exc:
        r.resolve_fy_for_date(_fys(db), a, value)
    assert exc.value.code == "BAD_DATE"


def test_outcomes_are_distinct():
    kinds = (r.BadDate, r.NoFinancialYear, r.FinancialYearClosed,
             r.FinancialYearLocked, r.AmbiguousFinancialYear)
    assert len({k.code for k in kinds}) == len(kinds)
    assert all(issubclass(k, r.FYResolutionError) for k in kinds)


def test_resolution_is_rls_scoped(db, set_tenant, company):
    org_id, a, b = company
    h.make_fy(db, org_id, a)
    set_tenant(org_id, b)
    # even naming A's company id, B's context sees nothing
    assert _fys(db).find_for_date(a, dt.date(2026, 4, 10)) == []
    with pytest.raises(r.NoFinancialYear):
        r.resolve_fy_for_date(_fys(db), b, "2026-04-10")


# --- D1.1.3: create_draft / edit_draft ---------------------------------------
def _draft(db, company, fy, date):
    org_id, a, _b = company
    led = h.ledgers_by_code(db, a, *_LED)
    journal = repo.SqlVoucherTypeRepo(db).find_by_code(a, "JOURNAL")
    return h.make_draft(db, org_id, a, fy.id, journal.id, date=date,
                        lines=h.balanced_lines(led, *_LED))


@pytest.mark.parametrize("date", [h.FY_START, h.FY_END])
def test_draft_on_a_boundary_date_is_accepted(db, company, date):
    fy = h.make_fy(db, company[0], company[1])
    assert _draft(db, company, fy, date).date == date


@pytest.mark.parametrize("date", [
    h.FY_START - dt.timedelta(days=1), h.FY_END + dt.timedelta(days=1)])
def test_draft_outside_its_fy_is_refused(db, company, date):
    fy = h.make_fy(db, company[0], company[1])
    with pytest.raises(vouchers.DateOutsideFinancialYear):
        _draft(db, company, fy, date)
    assert repo.SqlVoucherRepo(db).list_for_company(company[1]) == []


def test_short_first_year_uses_its_real_end_not_twelve_months(db, company):
    fy = h.make_fy(db, company[0], company[1], start=dt.date(2026, 7, 1),
                   end=h.FY_END, label="2026-27 (short)")
    with pytest.raises(vouchers.DateOutsideFinancialYear):
        _draft(db, company, fy, dt.date(2027, 4, 15))


def test_edit_cannot_move_a_draft_out_of_its_fy(db, company):
    fy = h.make_fy(db, company[0], company[1])
    draft = _draft(db, company, fy, h.FY_START)
    vrepo = repo.SqlVoucherRepo(db)
    with pytest.raises(vouchers.DateOutsideFinancialYear):
        vouchers.edit_draft(vrepo, draft.id, financial_year_repo=_fys(db),
                            date=h.NEXT_START)
    assert vrepo.get(draft.id).date == h.FY_START
