"""Trial-balance math (Phase C4.1) — pure, ORM-free (P3).

The trial balance is derived **strictly from the immutable journal**
(``ledger_entries``, ADR-0020 §2) — never from the mutable draft
``voucher_lines`` — so it reflects only what has actually been posted. There is
no stored running balance to drift: a ledger's balance is ``SUM(debit) -
SUM(credit)`` over its posted entries, in ``Decimal`` (ADR-0021).

This module is the pure core: given each ledger's aggregated debit/credit totals
(the service fetches them from the ledger-entry repository), it nets every ledger
onto a single side and returns the trial balance with its column totals. The
double-entry invariant guarantees ``total_debit == total_credit`` — over a
balanced set of vouchers every entry nets to zero company-wide, so the sum of the
net debit balances equals the sum of the net credit balances. ``is_balanced``
makes that assertion checkable.

Nothing here touches the ORM, the DB, or the repository — the service
(``app.services.trial_balance``) reads the balances through the port and hands
them here, then joins ledger identity (name/code/group nature) for presentation.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, List, Protocol

from app.domain.money import ZERO, quantize_money


class _LedgerBalance(Protocol):
    """The shape the builder needs from each aggregated row (the port's
    ``LedgerBalance`` satisfies it structurally — kept ORM-free here)."""

    ledger_id: uuid.UUID
    debit_total: Decimal
    credit_total: Decimal


@dataclass(frozen=True)
class TrialBalanceRow:
    """One ledger's net balance placed on a single side (ADR-0021 Decimals).

    Exactly one of ``debit`` / ``credit`` is non-zero: a net-debit ledger
    (``SUM(debit) > SUM(credit)``) carries its balance in ``debit``, a net-credit
    ledger in ``credit``. A ledger whose posted entries net to zero is omitted by
    the builder (it contributes nothing to either column)."""

    ledger_id: uuid.UUID
    debit: Decimal
    credit: Decimal


@dataclass(frozen=True)
class TrialBalance:
    """The company trial balance over a scope (a FY, optionally as-of a date).

    ``rows`` is one entry per ledger with a non-zero net balance; the column
    totals are the sums. ``is_balanced`` asserts the double-entry invariant
    (``total_debit == total_credit``) — a report that is not balanced signals a
    corrupt journal, never a normal state."""

    rows: List[TrialBalanceRow]
    total_debit: Decimal
    total_credit: Decimal

    @property
    def is_balanced(self) -> bool:
        return self.total_debit == self.total_credit


def build_trial_balance(balances: Iterable[_LedgerBalance]) -> TrialBalance:
    """Net each ledger's posted debit/credit totals onto one side and total the
    columns (C4.1). Pure: no I/O, Decimal throughout, ``ROUND_HALF_UP`` via the
    central money helper."""
    rows: List[TrialBalanceRow] = []
    total_debit = ZERO
    total_credit = ZERO
    for bal in balances:
        net = quantize_money(bal.debit_total - bal.credit_total)
        if net == ZERO:
            continue                     # a zero-net ledger adds nothing
        if net > ZERO:
            rows.append(TrialBalanceRow(bal.ledger_id, net, ZERO))
            total_debit += net
        else:
            rows.append(TrialBalanceRow(bal.ledger_id, ZERO, -net))
            total_credit += -net
    return TrialBalance(rows=rows, total_debit=quantize_money(total_debit),
                        total_credit=quantize_money(total_credit))
