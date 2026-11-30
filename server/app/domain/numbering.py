"""Voucher-number formatting (Phase C2.2 — pure, ORM-free).

The one place a printed voucher number is composed from a series counter
(ADR-0025 #3): ``prefix`` + the counter zero-padded to ``width``. Kept separate
from the persistence that makes gaplessness work (the ``SELECT … FOR UPDATE`` on
``voucher_number_sequences`` lives in the numbering adapter) so the format rule
is testable on its own and shared by every voucher type.

Example: ``format_voucher_number("S", 7, 4) == "S0007"``.
"""
from __future__ import annotations


def format_voucher_number(prefix: str, number: int, width: int) -> str:
    """Compose ``prefix`` + ``number`` zero-padded to ``width`` digits.

    ``number`` is the 1-based counter value for the voucher's series. A value
    with more digits than ``width`` is not truncated — the number simply grows
    past the pad (correctness beats a fixed width). ``width`` below 1 is treated
    as 1.
    """
    if number < 1:
        raise ValueError(f"voucher number must be >= 1, got {number}")
    return f"{prefix}{number:0{max(width, 1)}d}"
