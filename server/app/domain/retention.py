"""Retention of stored originals — the pure rules (plan 0021, ADR-0043).

No I/O, no clock reads: callers pass ``today``. Dates are calendar dates in
Asia/Kolkata (India has no DST, so a fixed +05:30 offset is exact).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def ist_date(moment: datetime) -> date:
    """The calendar date of ``moment`` in IST (naive values count as UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).date()
