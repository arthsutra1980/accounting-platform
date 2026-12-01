"""Cash / bank balance projection (plan 0010 BE8, contract K9/K10, ADR-0028 (3)).

Pure (no ORM, P3), Decimal throughout (ADR-0021). Given one ledger's posted
journal rows in a financial year, this voucher's net effect on it and its date,
answer: the balance as of the voucher date before / after this entry, and the
**lowest** running balance from the voucher date to the FY end once this entry
is added (later-dated posted entries included — a back-dated payment can push a
later day below zero).

``check`` turns that into the K9 status:
  * ``ok``    — the lowest balance stays ≥ 0, or the entry does not credit the
                ledger (money coming in is always fine);
  * ``block`` — a **cash** ledger the entry credits would dip below zero;
  * ``warn``  — the same for a **bank** ledger (overdraft is legitimate).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable, Tuple

from .money import ZERO, quantize_money

STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_BLOCK = "block"

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")

Row = Tuple[date, Decimal, Decimal]          # (entry_date, debit, credit)


@dataclass(frozen=True)
class Projection:
    before: Decimal          # posted balance (Dr − Cr) as of ``on``
    after: Decimal           # before + this entry's effect
    lowest: Decimal          # min running balance from ``on`` to FY end
    lowest_on: date


def project(rows: Iterable[Row], effect: Decimal, on: date,
            fy_end: date) -> Projection:
    """Project one ledger. ``effect`` is this entry's signed Dr − Cr on it."""
    ordered = sorted(rows, key=lambda r: r[0])
    before = sum((d - c for dt, d, c in ordered if dt <= on), ZERO)
    after = before + effect
    lowest, lowest_on = after, on
    running = after
    later = [r for r in ordered if on < r[0] <= fy_end]
    i = 0
    while i < len(later):
        day = later[i][0]
        while i < len(later) and later[i][0] == day:
            running += later[i][1] - later[i][2]
            i += 1
        if running < lowest:
            lowest, lowest_on = running, day
    return Projection(quantize_money(before), quantize_money(after),
                      quantize_money(lowest), lowest_on)


def format_inr(amount: Decimal) -> str:
    """``₹1,50,000.00`` — Indian digit grouping, 2 dp, no sign."""
    q = quantize_money(abs(amount))
    whole, frac = f"{q:.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"₹{whole}.{frac}"


def format_day(d: date) -> str:
    """``1-Dec-2026``."""
    return f"{d.day}-{_MONTHS[d.month - 1]}-{d.year}"


@dataclass(frozen=True)
class Check:
    status: str
    message: str


def check(p: Projection, *, kind: str, ledger_name: str,
          effect: Decimal) -> Check:
    """The K9 status + message for a ``cash`` / ``bank`` ledger."""
    credits = effect < ZERO
    if p.lowest >= ZERO or not credits:
        return Check(STATUS_OK,
                     f"{ledger_name} after this: {_signed(p.after)}")
    short = format_inr(p.lowest)
    when = format_day(p.lowest_on)
    if kind == "cash":
        return Check(STATUS_BLOCK,
                     f"{ledger_name} would go {short} below zero on {when}. "
                     f"Record the cash coming in first.")
    return Check(STATUS_WARN,
                 f"{ledger_name} would be overdrawn by {short} on {when}.")


def _signed(amount: Decimal) -> str:
    return ("-" if amount < ZERO else "") + format_inr(amount)
