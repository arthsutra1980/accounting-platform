"""Port: the immutable posted journal (Phase C2, ADR-0020).

``ledger_entries`` is append-only — the book of record. This port deliberately
exposes **no update or delete**: the only write is ``add_entries`` (called once,
inside the posting transaction, by ``app.services.posting``), and the DB trigger
added in the C2 migration rejects any UPDATE/DELETE even via direct SQL (C2.5).
Reads are for verification / trial balance (C4). Money crosses as ``Decimal``
(ADR-0021).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date as date_t
from datetime import datetime
from decimal import Decimal
from typing import Collection, List, Optional, Protocol

from .dto import LedgerEntry

_ZERO = Decimal("0.00")


@dataclass(frozen=True)
class LedgerBalance:
    """A ledger's aggregated posted balance over a scope (Decimal). ``net`` is
    ``debit - credit`` (> 0 = net debit). Used by FY close to carry balance-sheet
    closing balances forward (C3.5); the full trial balance is C4."""

    ledger_id: uuid.UUID
    debit_total: Decimal
    credit_total: Decimal

    @property
    def net(self) -> Decimal:
        return self.debit_total - self.credit_total


@dataclass(frozen=True)
class StatementLine:
    """One posted line of a ledger with its voucher's header facts (the
    ledger statement, plan 0011 M7)."""

    entry_date: date_t
    voucher_id: uuid.UUID
    line_no: int
    debit: Decimal
    credit: Decimal
    narration: Optional[str]            # the line's own
    voucher_number: Optional[str]
    voucher_status: str
    voucher_narration: Optional[str]
    voucher_type_name: str
    posted_at: Optional[datetime]


@dataclass(frozen=True)
class NamedEntry:
    """A posted line of some voucher with its ledger's name (statement
    particulars)."""

    voucher_id: uuid.UUID
    line_no: int
    ledger_id: uuid.UUID
    ledger_name: str
    debit: Decimal
    credit: Decimal


@dataclass(frozen=True)
class LedgerEntryInput:
    """One posted journal line to append (already Decimal-quantized). ``line_no``
    mirrors the source draft line; ``period_id`` is NULL until C3 wires periods."""

    ledger_id: uuid.UUID
    line_no: int
    entry_date: date_t
    debit: Decimal = _ZERO
    credit: Decimal = _ZERO
    narration: Optional[str] = None
    bill_ref: Optional[str] = None
    bill_type: Optional[str] = None
    cost_centre_id: Optional[uuid.UUID] = None
    period_id: Optional[uuid.UUID] = None


class LedgerEntryRepo(Protocol):
    def add_entries(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    fy_id: uuid.UUID, voucher_id: uuid.UUID,
                    posted_by: Optional[uuid.UUID],
                    posted_at: datetime,
                    entries: List[LedgerEntryInput]) -> List[LedgerEntry]:
        """Append the posted journal for one voucher (the sole writer). The
        ``(voucher_id, line_no)`` UNIQUE makes a replayed posting set collide, so
        a double-post writes at most one journal."""
        ...

    def list_for_voucher(self, voucher_id: uuid.UUID) -> List[LedgerEntry]:
        """The posted journal lines for one voucher (ordered by ``line_no``)."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[LedgerEntry]:
        """Every posted journal line for a company (verification / tests)."""
        ...

    def list_for_ledger(self, ledger_id: uuid.UUID, *,
                        fy_id: Optional[uuid.UUID] = None,
                        as_of: Optional[date_t] = None) -> List[LedgerEntry]:
        """One ledger's posted journal lines, oldest first — the ledger view
        (C4.4). Optionally confined to a financial year and/or dated on or before
        ``as_of``. RLS scopes it to the active company."""
        ...

    def ledger_balances(self, fy_id: uuid.UUID, *,
                        as_of: Optional[date_t] = None) -> List["LedgerBalance"]:
        """Per-ledger ``SUM(debit)`` / ``SUM(credit)`` over a financial year's
        posted journal (Decimal). ``as_of`` confines the sum to entries dated on
        or before that date (the as-of-date trial balance, C4.1); omitted = the
        whole FY. Feeds FY-close carry-forward (C3.5) and the trial balance."""
        ...

    def balances(self, fy_id: uuid.UUID, *, opening: Optional[bool] = None,
                 before: Optional[date_t] = None,
                 ledger_ids: Optional[Collection[uuid.UUID]] = None
                 ) -> List["LedgerBalance"]:
        """Per-ledger ``SUM(debit)`` / ``SUM(credit)`` over a FY's posted
        journal in ONE aggregate query (plan 0011 BE4). ``opening``: True =
        only entries of ``OPENING_BALANCE``-type vouchers, False = all but
        those, None = all. ``before`` keeps entries dated strictly before it;
        ``ledger_ids`` limits the ledgers. Ledgers with no matching entry are
        absent."""
        ...

    def statement_lines(self, ledger_id: uuid.UUID, fy_id: uuid.UUID, *,
                        date_from: date_t, date_to: date_t,
                        limit: int) -> List[StatementLine]:
        """The ledger's posted lines in the FY dated ``date_from..date_to``,
        EXCLUDING ``OPENING_BALANCE``-type vouchers, ordered by date, voucher
        ``posted_at``, line_no; at most ``limit`` rows (one query)."""
        ...

    def named_entries(self, voucher_ids: Collection[uuid.UUID]
                      ) -> List[NamedEntry]:
        """Every posted line of these vouchers with its ledger name, ordered
        by voucher then line_no (one query)."""
        ...
