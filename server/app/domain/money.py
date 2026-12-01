"""Central money / decimal helpers for the accounting engine (ADR-0021).

The ONE place money rounding is defined. Every monetary value in the engine is a
Python ``Decimal`` mapped to a Postgres ``NUMERIC`` column (never ``float``); the
scales are fixed per ADR-0021:

    money / amounts      NUMERIC(18,2)   (debit, credit, taxable value, totals)
    quantity             NUMERIC(18,3)
    unit rate / price    NUMERIC(18,4)
    percentage           NUMERIC(9,4)

Rounding mode is ``ROUND_HALF_UP`` everywhere (Indian commercial / GST
convention — NOT banker's HALF_EVEN). ``quantize_money`` is the single rounding
helper the whole engine routes through, so there is no per-call ambiguity.

Phase C0 (masters-lite) has no money columns yet, but the helper is established
here so C1+ (voucher lines, ledger entries, posting, trial balance) all share it.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Union

# The money quantum: two decimal places (paise). All money is rounded to this.
MONEY_QUANTUM = Decimal("0.01")
QTY_QUANTUM = Decimal("0.001")
RATE_QUANTUM = Decimal("0.0001")
PCT_QUANTUM = Decimal("0.0001")

ZERO = Decimal("0.00")

Number = Union[Decimal, int, str]


def to_decimal(value: Number) -> Decimal:
    """Coerce an int/str/Decimal to ``Decimal`` *without* passing through float.

    A ``float`` is rejected on purpose — binary floats carry rounding error that
    is poison in a ledger (``0.1 + 0.2 != 0.3``). Callers holding a float (e.g.
    the extraction reader) must ``str()`` it first so the decimal value is exact
    to what was printed, then quantize.
    """
    if isinstance(value, float):
        raise TypeError(
            "refusing to build a money Decimal from float; str() it first so the "
            "value is exact (ADR-0021)")
    return value if isinstance(value, Decimal) else Decimal(value)


def quantize_money(value: Number) -> Decimal:
    """Round a value to money scale (2 dp) using ``ROUND_HALF_UP`` (ADR-0021).

    The single money-rounding helper for the whole engine.
    """
    return to_decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


RUPEE_QUANTUM = Decimal("1")


def round_to_rupee(value: Number) -> Decimal:
    """Round to the whole rupee with ``ROUND_HALF_UP``, returned at money scale
    (``1179.99`` → ``1180.00``). The invoice-total round-off rule of ADR-0021 §3."""
    return quantize_money(
        to_decimal(value).quantize(RUPEE_QUANTUM, rounding=ROUND_HALF_UP))
