"""Dates inside one financial year (plan 0012 S1; plan 0014 D6).

Every dated read (stock page, reports) takes raw query strings and resolves them
against ONE FY: a malformed or out-of-year date is a ``QueryInputError`` (→ 422).
Pure apart from the clock (``today`` is injectable).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional, Tuple

from app.ports import dto

_IST = timezone(timedelta(hours=5, minutes=30))


class QueryInputError(ValueError):
    """A bad as_of / date range / query parameter (→ 422)."""


def today_ist() -> date:
    return datetime.now(_IST).date()


def parse_date(raw: str, field: str) -> date:
    try:
        if not isinstance(raw, str) or len(raw) != 10:
            raise ValueError
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise QueryInputError(f"{field} must be a date (YYYY-MM-DD)") from exc


def _in_fy(fy: dto.FinancialYear, raw: str, field: str) -> date:
    d = parse_date(raw, field)
    if not (fy.start_date <= d <= fy.end_date):
        raise QueryInputError(
            f"{field} must lie in {fy.label} ({fy.start_date.isoformat()} to "
            f"{fy.end_date.isoformat()})")
    return d


def resolve_as_of(fy: dto.FinancialYear, raw: Optional[str], *,
                  today: Optional[date] = None,
                  field: str = "as_of") -> date:
    """``as_of``: given → must lie in the FY (else 422); omitted → today in
    Asia/Kolkata clamped into [FY start, FY end]."""
    if raw is None or raw == "":
        d = today or today_ist()
        return min(max(d, fy.start_date), fy.end_date)
    return _in_fy(fy, raw, field)


def resolve_range(fy: dto.FinancialYear, raw_from: Optional[str],
                  raw_to: Optional[str], *,
                  today: Optional[date] = None) -> Tuple[date, date]:
    """A report range (plan 0014 D6): ``from`` defaults to the FY start, ``to``
    to the ``as_of`` default; both inside the FY and ``from <= to``."""
    d_from = _in_fy(fy, raw_from, "from") if raw_from else fy.start_date
    d_to = resolve_as_of(fy, raw_to, today=today, field="to")
    if d_from > d_to:
        raise QueryInputError("from must not be after to")
    return d_from, d_to
