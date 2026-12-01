"""A new company's books: masters + first financial year (plan 0010 BE5, K3/K5).

ADR-0028 (1): creating a company also seeds its chart of accounts and creates
its first FY (with 12 open monthly periods) in the **same transaction**, so the
company is usable at once. ORM-free apart from the RLS seam the caller hands in
(P3): orchestrates the existing ``masters_seed`` and ``periods`` services.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Iterable, Optional

from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.financial_period_repo import FinancialPeriodRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.voucher_type_repo import VoucherTypeRepo
from app.services import masters_seed, periods


class FYInputError(ValueError):
    """A malformed FY start / a non-contiguous FY (→ 422)."""


def today() -> date:
    """The server's "today" (a seam so API tests can pin the clock)."""
    return date.today()


def default_fy_start(on: date) -> date:
    """1 April of the Indian financial year containing ``on``."""
    return date(on.year if on.month >= 4 else on.year - 1, 4, 1)


def parse_fy_start(value: Optional[str]) -> Optional[date]:
    """``fy_start`` from the create body: blank → None; else an ISO date that is
    the 1st of a month (K3), else ``FYInputError``."""
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        d = date.fromisoformat(raw[:10])
    except ValueError as exc:
        raise FYInputError("fy_start must be an ISO date (YYYY-MM-DD)") from exc
    if d.day != 1:
        raise FYInputError("fy_start must be the 1st of a month")
    return d


def fy_end(start: date) -> date:
    """start + 1 year − 1 day (start is the 1st of a month)."""
    return date(start.year + 1, start.month, 1) - timedelta(days=1)


def fy_label(start: date) -> str:
    """``"FY YYYY-YY"`` — e.g. ``"FY 2026-27"`` for a year starting 2026."""
    return f"FY {start.year}-{(start.year + 1) % 100:02d}"


def check_contiguous(existing: Iterable[dto.FinancialYear], start: date) -> None:
    """K5: a new FY must start the day after the latest existing FY ends."""
    rows = list(existing)
    if not rows:
        return
    latest = max(rows, key=lambda f: f.end_date)
    expected = latest.end_date + timedelta(days=1)
    if start != expected:
        raise FYInputError(
            f"start_date must be {expected.isoformat()} — the day after "
            f"{latest.label} ends (financial years cannot overlap or leave a gap)")


def setup_books(*, org_id: uuid.UUID, company_id: uuid.UUID, start: date,
                groups: AccountGroupRepo, ledgers: LedgerRepo,
                voucher_types: VoucherTypeRepo, fy_repo: FinancialYearRepo,
                period_repo: FinancialPeriodRepo) -> dto.FinancialYear:
    """Seed the masters and create the first FY + its 12 open periods. The
    caller must already have set the RLS context to ``company_id``."""
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id, groups=groups, ledgers=ledgers,
        voucher_types=voucher_types)
    return periods.create_financial_year(
        fy_repo=fy_repo, period_repo=period_repo, org_id=org_id,
        company_id=company_id, start_date=start, end_date=fy_end(start),
        label=fy_label(start))
