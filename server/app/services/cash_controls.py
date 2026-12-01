"""Cash / bank balance checks for the New entry preview and for posting
(plan 0010 BE8, contract K9 + K10, ADR-0028 (3)).

``balance_checks`` builds the K9 ``balance_checks`` array for a set of lines
(the preview). ``enforce_no_negative_cash`` is the K10 posting rule: for every
**cash** ledger a voucher credits, refuse (``CashShortfall`` → 409) when the
running balance would dip below zero on any day from the voucher date to the FY
end. Banks are never blocked. The projection maths is pure
(``app.domain.cash_projection``); this module only reads the ports.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Tuple

from app.domain import cash_projection as cp
from app.domain import ledger_kind
from app.domain.money import ZERO
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo

CHECKED_KINDS = (ledger_kind.KIND_CASH, ledger_kind.KIND_BANK)

LineEffect = Tuple[uuid.UUID, Decimal, Decimal]      # (ledger_id, debit, credit)


def _net_effects(lines: Iterable[LineEffect]) -> Dict[uuid.UUID, Decimal]:
    """Per-ledger signed Dr − Cr of the lines, in first-seen order."""
    out: Dict[uuid.UUID, Decimal] = {}
    for lid, debit, credit in lines:
        out[lid] = out.get(lid, ZERO) + debit - credit
    return out


def _kind(led: dto.Ledger, groups: AccountGroupRepo) -> str:
    group = groups.get(led.account_group_id)
    if group is None:
        return ledger_kind.KIND_OTHER
    return ledger_kind.ledger_kind(led, group, None,
                                   ledger_kind.group_lineage(group, groups.get))


def _project(entries: LedgerEntryRepo, ledger_id: uuid.UUID,
             fy: dto.FinancialYear, effect: Decimal, on: date) -> cp.Projection:
    rows = [(e.entry_date, e.debit, e.credit)
            for e in entries.list_for_ledger(ledger_id, fy_id=fy.id)]
    return cp.project(rows, effect, on, fy.end_date)


def balance_checks(lines: Iterable[LineEffect], *, on: date,
                   fy: dto.FinancialYear, ledgers: LedgerRepo,
                   groups: AccountGroupRepo,
                   entries: LedgerEntryRepo) -> List[dict]:
    """The K9 array: one object per cash/bank ledger among ``lines``."""
    out: List[dict] = []
    for lid, effect in _net_effects(lines).items():
        led = ledgers.get(lid)
        if led is None:
            continue
        kind = _kind(led, groups)
        if kind not in CHECKED_KINDS:
            continue
        p = _project(entries, lid, fy, effect, on)
        chk = cp.check(p, kind=kind, ledger_name=led.name, effect=effect)
        out.append({"ledger_id": str(lid), "ledger_name": led.name,
                    "kind": kind, "balance_before": str(p.before),
                    "balance_after": str(p.after),
                    "lowest_after": str(p.lowest),
                    "lowest_on": p.lowest_on.isoformat(),
                    "status": chk.status, "message": chk.message})
    return out


class CashShortfall(ValueError):
    """Posting would take a cash ledger below zero (K10 → 409)."""


def enforce_no_negative_cash(voucher: dto.Voucher, *, fy: dto.FinancialYear,
                             ledgers: LedgerRepo, groups: AccountGroupRepo,
                             entries: LedgerEntryRepo) -> None:
    """K10: raise ``CashShortfall`` (the K9 message) if ``voucher`` credits a
    cash ledger whose running balance would go below zero. Each such ledger is
    row-locked first (sorted, so concurrent posts cannot deadlock) so two posts
    cannot both spend the same cash."""
    effects = _net_effects((ln.ledger_id, ln.debit, ln.credit)
                           for ln in voucher.lines)
    credited: List[Tuple[uuid.UUID, dto.Ledger]] = []
    for lid, effect in effects.items():
        if effect >= ZERO:
            continue
        led = ledgers.get(lid)
        if led is not None and _kind(led, groups) == ledger_kind.KIND_CASH:
            credited.append((lid, led))
    for lid, led in sorted(credited, key=lambda x: str(x[0])):
        ledgers.lock(lid)
        effect = effects[lid]
        p = _project(entries, lid, fy, effect, voucher.date)
        chk = cp.check(p, kind=ledger_kind.KIND_CASH, ledger_name=led.name,
                       effect=effect)
        if chk.status == cp.STATUS_BLOCK:
            raise CashShortfall(chk.message)
