"""Period + financial-year math (Phase C3) — pure, ORM-free (P3).

Monthly period control (ADR-0025 #6): a financial year is divided into **12
monthly periods**, indexed ``1..12`` from the FY's start month (an Indian FY
starts in April, so period 1 = April, period 12 = March). A posting's date maps
to exactly one period via :func:`fy_month_index`; the posting/correction services
resolve that period and refuse a write into a ``locked`` one.

Nothing here touches the ORM or the DB — the services read these helpers and the
five account-group natures (``asset|liability|income|expense|equity``) to split
balance-sheet ledgers (carry forward) from P&L ledgers (close to retained
earnings) at FY close.
"""
from __future__ import annotations

from datetime import date

# Period / FY statuses (mirror the DB string columns).
PERIOD_OPEN = "open"
PERIOD_LOCKED = "locked"

FY_OPEN = "open"       # live — postings allowed into open months
FY_CLOSED = "closed"   # closed: periods locked + opening generated, still
                       # regenerable while not finally locked (ADR-0025 #6)
FY_LOCKED = "locked"   # finally locked: opening is fixed, no unlock/regeneration

MONTHS_IN_FY = 12

# Account-group natures that live on the balance sheet (carry forward at close)
# vs the P&L (reset to 0, net transferred to retained earnings) — ADR-0025 #6.
BALANCE_SHEET_NATURES = frozenset({"asset", "liability", "equity"})
PNL_NATURES = frozenset({"income", "expense"})


def fy_month_index(fy_start: date, entry_date: date) -> int:
    """The 1..12 period index of ``entry_date`` within the FY starting
    ``fy_start``. Period 1 is the FY's start month.

    Raises ``ValueError`` if ``entry_date`` falls outside the 12-month FY — a
    posting whose date is not in its financial year is a programming/validation
    error, surfaced loudly rather than silently mis-filed.
    """
    index = (entry_date.year - fy_start.year) * 12 \
        + (entry_date.month - fy_start.month) + 1
    if not 1 <= index <= MONTHS_IN_FY:
        raise ValueError(
            f"date {entry_date.isoformat()} is not within the financial year "
            f"starting {fy_start.isoformat()} (month index {index}, must be "
            f"1..{MONTHS_IN_FY})")
    return index


def date_in_range(start: date, end: date, entry_date: date) -> bool:
    """Whether ``entry_date`` lies in the inclusive ``[start, end]`` range."""
    return start <= entry_date <= end


def is_balance_sheet(nature: str) -> bool:
    """True for an asset/liability/equity ledger (carried forward at FY close)."""
    return nature in BALANCE_SHEET_NATURES
