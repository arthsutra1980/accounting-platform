"""Retention of stored originals — the pure rules (plan 0021, ADR-0043).

No I/O and no clock reads: callers pass ``today``. Dates are calendar dates in
Asia/Kolkata (India has no DST, so a fixed +05:30 offset is exact).

A document that still holds a stored original is in exactly one class:

* ``books`` — at least one voucher was made from it (any status). Kept until
  the end of the financial year of its **latest** voucher date + N years.
* ``short`` — no voucher, and it was discarded, ``failed`` or
  ``rejected_duplicate``. Kept ``SHORT_DAYS`` days from the event.
* hold (``None``) — everything else. Never deleted.

``retain_until`` on the row is only an *index* of this rule: the delete pass
re-derives the class and date (``derive``) before it deletes anything, so a
missed stamp can only delay a deletion.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Sequence, Tuple

IST = timezone(timedelta(hours=5, minutes=30))

BOOKS = "books"
SHORT = "short"

CHOICES = (8, 10, 12)               # years after FY end; no choice below 8
DEFAULT_YEARS = 8
SHORT_DAYS = 30                     # discarded / failed / duplicate uploads
GRACE_DAYS = 7                      # an earlier date never lands before today+7
SWEEP_FLOOR_DAYS = 30               # nothing becomes due the night it is stamped

_FAILED = "failed"
_REJECTED_DUPLICATE = "rejected_duplicate"

FyRange = Tuple[date, date]         # (start_date, end_date), inclusive


def ist_date(moment: datetime) -> date:
    """The calendar date of ``moment`` in IST (naive values count as UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).date()


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_day(d: date) -> str:
    """``31 Mar 2035`` — the form the API's messages use."""
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def _on(year: int, month: int, day: int) -> date:
    """``year-month-day``, with 29 Feb falling back to 28 Feb."""
    try:
        return date(year, month, day)
    except ValueError:
        return date(year, month, 28)


def add_years(d: date, years: int) -> date:
    """Same day and month ``years`` later (29 Feb → 28 Feb)."""
    return _on(d.year + years, d.month, d.day)


def fy_end(d: date, fy_rows: Sequence[FyRange],
           fy_start: Optional[date] = None) -> date:
    """The last day of the financial year containing ``d``: the ``end_date`` of
    the company's FY row that contains it (the latest end if several overlap);
    with none, derived from ``fy_start``'s month and day (default 1 April): the
    day before the next FY start after ``d``."""
    ends = [end for start, end in fy_rows if start <= d <= end]
    if ends:
        return max(ends)
    month, day = (fy_start.month, fy_start.day) if fy_start else (4, 1)
    nxt = _on(d.year, month, day)
    if nxt <= d:
        nxt = _on(d.year + 1, month, day)
    return nxt - timedelta(days=1)


@dataclass(frozen=True)
class Facts:
    """What the rule needs to know about one document."""
    has_original: bool                   # storage_ref set, not deleted
    status: str
    discarded_on: Optional[date]         # IST date of ``discarded_at``
    status_changed_on: Optional[date]    # IST date of the last status change
    last_voucher_date: Optional[date]    # latest date over ALL its vouchers


@dataclass(frozen=True)
class Derived:
    retention_class: str
    retain_until: date


def classify(f: Facts) -> Optional[str]:
    """``books`` | ``short`` | None (hold)."""
    if not f.has_original:
        return None
    if f.last_voucher_date is not None:
        return BOOKS
    if f.discarded_on is not None or f.status in (_FAILED, _REJECTED_DUPLICATE):
        return SHORT
    return None


def retain_until(f: Facts, *, years: int, fy_rows: Sequence[FyRange],
                 fy_start: Optional[date] = None) -> Optional[date]:
    """The rule's date for ``f`` (no grace, no floor), or None for a hold."""
    klass = classify(f)
    if klass == BOOKS:
        return add_years(fy_end(f.last_voucher_date, fy_rows, fy_start), years)
    if klass == SHORT:
        event = f.discarded_on or f.status_changed_on
        return None if event is None else event + timedelta(days=SHORT_DAYS)
    return None


def derive(f: Facts, *, years: int, fy_rows: Sequence[FyRange],
           fy_start: Optional[date] = None) -> Optional[Derived]:
    """Class + date as the rule says today, or None for a hold."""
    klass = classify(f)
    until = retain_until(f, years=years, fy_rows=fy_rows, fy_start=fy_start)
    if klass is None or until is None:
        return None
    return Derived(klass, until)


def apply_grace(old: Optional[date], new: date, today: date) -> date:
    """A change that moves a date earlier never brings it nearer than
    ``today + 7``: ``greatest(new, least(old, today + 7))``. A date already due
    within 7 days keeps its old date. Later or first dates pass unchanged."""
    if old is None or new >= old:
        return new
    return max(new, min(old, today + timedelta(days=GRACE_DAYS)))


def sweep_floor(stamp: date, today: date) -> date:
    """A stamp written by the nightly stamp pass or the backfill is never
    earlier than run day + 30."""
    return max(stamp, today + timedelta(days=SWEEP_FLOOR_DAYS))


def first_stamp_floor(stamp: date, today: date) -> date:
    """A hook that stamps a document for the first time (it was a hold) never
    makes it due sooner than ``today + 7``: what the user is working on
    doesn't vanish the same night."""
    return max(stamp, today + timedelta(days=GRACE_DAYS))


def next_stamp(old: Optional[date], derived: Optional[Derived], *,
               today: date, mode: str = "hook") -> Optional[date]:
    """The date to write for a document currently stamped ``old`` (None =
    unstamped) whose rule now says ``derived``. ``mode`` is ``"hook"`` (an
    event just happened) or ``"sweep"`` (the nightly stamp pass / backfill).
    None = hold: the stamp is cleared."""
    if derived is None:
        return None
    if old is None:
        return (sweep_floor if mode == "sweep" else first_stamp_floor)(
            derived.retain_until, today)
    return apply_grace(old, derived.retain_until, today)


def is_due(until: Optional[date], today: date) -> bool:
    """An object is deleted when ``retain_until <= today``."""
    return until is not None and until <= today
