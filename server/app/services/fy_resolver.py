"""Which financial year does a document date belong to? (plan 0005, D1.1)

There is no "current FY" fallback: either exactly one **open** financial year
contains the date, or a typed error says why not. Each error carries a stable
``code`` for per-item API results. ORM-free (P3).
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Union

from app.domain import periods
from app.ports import dto
from app.ports.financial_year_repo import FinancialYearRepo

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class FYResolutionError(ValueError):
    """No financial year can take a posting for this date."""

    code: str


class BadDate(FYResolutionError):
    """Missing, not ``YYYY-MM-DD``, or not a real calendar date."""

    code = "BAD_DATE"


class NoFinancialYear(FYResolutionError):
    """No financial year covers the date; it has to be created."""

    code = "NO_FY"


class FinancialYearClosed(FYResolutionError):
    code = "FY_CLOSED"


class FinancialYearLocked(FYResolutionError):
    code = "FY_LOCKED"


class AmbiguousFinancialYear(FYResolutionError):
    """Overlapping financial years cover the date (the schema does not forbid
    overlap), so choosing one would be a guess."""

    code = "AMBIGUOUS"


def parse_entry_date(value: Union[str, date, None]) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and _ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise BadDate(f"{value!r} is not a valid YYYY-MM-DD date")


def resolve_fy_for_date(fy_repo: FinancialYearRepo, company_id: uuid.UUID,
                        value: Union[str, date, None]) -> dto.FinancialYear:
    """The one open financial year of ``company_id`` containing ``value``.
    Raises a ``FYResolutionError`` subclass otherwise."""
    entry_date = parse_entry_date(value)
    matches = fy_repo.find_for_date(company_id, entry_date)
    day = entry_date.isoformat()
    if not matches:
        raise NoFinancialYear(f"no financial year covers {day}; create it first")
    if len(matches) > 1:
        labels = ", ".join(fy.label for fy in matches)
        raise AmbiguousFinancialYear(
            f"{day} falls in more than one financial year ({labels})")
    fy = matches[0]
    if fy.status == periods.FY_OPEN:
        return fy
    error = (FinancialYearLocked if fy.status == periods.FY_LOCKED
             else FinancialYearClosed)
    raise error(f"financial year {fy.label} covering {day} is {fy.status}")
