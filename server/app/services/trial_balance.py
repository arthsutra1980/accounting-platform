"""Trial-balance + ledger-view service (Phase C4.1).

Reads the immutable journal (``ledger_entries``) through the ports and presents
it two ways, both strictly from posted entries (ADR-0020 §2) and in ``Decimal``
(ADR-0021):

  * :func:`trial_balance` — the company trial balance for a financial year
    (optionally as-of a date): every ledger's net posted balance on a single
    side, with column totals that must satisfy ``total_debit == total_credit``.
    The net/column math is the pure domain (``app.domain.trial_balance``); this
    service only fetches the aggregated balances and joins each ledger's identity
    (name / stable code / account-group nature) for presentation.

  * :func:`ledger_view` — one ledger's posted lines (oldest first) with its
    running/closing net balance, for the ledger drill-down (C4.4).

Orchestrates ports only (ORM-free, P3); runs in the caller's RLS-scoped
transaction, so both reads are already confined to the active company.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional

from app.domain import trial_balance as _tb
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo


class TrialBalanceError(ValueError):
    """The trial balance cannot be produced (an entry references a ledger/group
    that cannot be resolved — a corrupt journal, surfaced loudly)."""


@dataclass(frozen=True)
class TrialBalanceLine:
    """One presented trial-balance line: a ledger's net balance on one side, with
    its identity for display. Exactly one of ``debit`` / ``credit`` is non-zero."""

    ledger_id: uuid.UUID
    code: Optional[str]
    name: str
    nature: str
    debit: Decimal
    credit: Decimal


@dataclass(frozen=True)
class TrialBalanceReport:
    """The company trial balance for a FY (optionally as-of a date). ``balanced``
    asserts the double-entry invariant (Dr total == Cr total)."""

    fy_id: uuid.UUID
    as_of: Optional[date]
    lines: List[TrialBalanceLine]
    total_debit: Decimal
    total_credit: Decimal
    balanced: bool


@dataclass(frozen=True)
class LedgerBalanceView:
    """One ledger's posted entries + its closing net balance (the ledger view)."""

    ledger_id: uuid.UUID
    code: Optional[str]
    name: str
    nature: str
    entries: List[dto.LedgerEntry]
    total_debit: Decimal
    total_credit: Decimal
    net: Decimal                    # debit - credit (> 0 = net debit)


def _nature_resolver(ledger_repo: LedgerRepo, group_repo: AccountGroupRepo):
    """Cached ledger_id → (Ledger, group nature) lookup, so a trial balance over
    N ledgers does not re-fetch a group per row."""
    ledger_cache: Dict[uuid.UUID, dto.Ledger] = {}
    nature_cache: Dict[uuid.UUID, str] = {}

    def resolve(ledger_id: uuid.UUID) -> tuple[dto.Ledger, str]:
        led = ledger_cache.get(ledger_id)
        if led is None:
            led = ledger_repo.get(ledger_id)
            if led is None:
                raise TrialBalanceError(
                    f"ledger {ledger_id} in the journal no longer exists")
            ledger_cache[ledger_id] = led
        nature = nature_cache.get(led.account_group_id)
        if nature is None:
            grp = group_repo.get(led.account_group_id)
            if grp is None:
                raise TrialBalanceError(
                    f"account group {led.account_group_id} for ledger "
                    f"{ledger_id} no longer exists")
            nature = grp.nature
            nature_cache[led.account_group_id] = nature
        return led, nature

    return resolve


def trial_balance(*, entry_repo: LedgerEntryRepo, ledger_repo: LedgerRepo,
                  account_group_repo: AccountGroupRepo, fy_id: uuid.UUID,
                  as_of: Optional[date] = None) -> TrialBalanceReport:
    """The company trial balance for ``fy_id`` (optionally as-of ``as_of``),
    computed strictly from ``ledger_entries`` (C4.1). ``balanced`` is the
    Dr=Cr invariant check. Lines are ordered by ledger name for a stable report.
    """
    balances = entry_repo.ledger_balances(fy_id, as_of=as_of)
    tb = _tb.build_trial_balance(balances)
    resolve = _nature_resolver(ledger_repo, account_group_repo)

    lines: List[TrialBalanceLine] = []
    for row in tb.rows:
        led, nature = resolve(row.ledger_id)
        lines.append(TrialBalanceLine(
            ledger_id=row.ledger_id, code=led.code, name=led.name,
            nature=nature, debit=row.debit, credit=row.credit))
    lines.sort(key=lambda ln: ln.name.lower())
    return TrialBalanceReport(
        fy_id=fy_id, as_of=as_of, lines=lines, total_debit=tb.total_debit,
        total_credit=tb.total_credit, balanced=tb.is_balanced)


def ledger_view(*, entry_repo: LedgerEntryRepo, ledger_repo: LedgerRepo,
                account_group_repo: AccountGroupRepo, ledger_id: uuid.UUID,
                fy_id: Optional[uuid.UUID] = None,
                as_of: Optional[date] = None) -> LedgerBalanceView:
    """One ledger's posted entries (oldest first) + its closing net balance
    (C4.1/C4.4). Scoped to a FY and/or as-of a date when given. Raises
    ``LookupError`` if the ledger is not in the active company (RLS → None)."""
    led = ledger_repo.get(ledger_id)
    if led is None:
        raise LookupError(f"ledger {ledger_id} not found")
    grp = account_group_repo.get(led.account_group_id)
    nature = grp.nature if grp is not None else ""

    entries = entry_repo.list_for_ledger(ledger_id, fy_id=fy_id, as_of=as_of)
    total_debit = quantize_money(sum((e.debit for e in entries), ZERO))
    total_credit = quantize_money(sum((e.credit for e in entries), ZERO))
    return LedgerBalanceView(
        ledger_id=ledger_id, code=led.code, name=led.name, nature=nature,
        entries=entries, total_debit=total_debit, total_credit=total_credit,
        net=quantize_money(total_debit - total_credit))
