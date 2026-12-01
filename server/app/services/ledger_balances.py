"""Per-ledger opening / closing balances and usage flags (plan 0011 BE4).

The Masters screens (chart of accounts M1, parties M2) and the ledger statement
(M7) read a FY's balances from the immutable journal (ADR-0020) through two
aggregate port calls plus one usage query — the query count does not grow with
the number of ledgers:

  * ``opening_net`` = net of ALL entries of ``OPENING_BALANCE``-type vouchers in
    the FY (a cancelled/regenerated opening and its contra net to zero, so only
    the live one counts — manual 0010 openings and FY-close openings alike);
  * ``closing_net`` = net of ALL entries of the FY — identical to the trial
    balance's ``ledger_balances`` by construction.

Nets are signed 2-dp Decimals, Dr positive / Cr negative (ADR-0029, P4).
ORM-free (P3): orchestrates the ports in the request's RLS-scoped transaction.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Collection, Dict, Optional

from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo, LedgerUsage
from app.services.company import books_status

NO_FY_MESSAGE = "This company has no financial year yet"


class FinancialYearNotFound(LookupError):
    """``fy_id`` is not a financial year of the active company (→ 404)."""


class NoFinancialYear(ValueError):
    """The company has no financial year at all (→ 409)."""


@dataclass(frozen=True)
class LedgerFigures:
    """A ledger's FY figures (signed, Dr positive)."""

    opening_net: object = ZERO          # Decimal
    closing_net: object = ZERO          # Decimal


def resolve_fy(fy_repo: FinancialYearRepo, company_id: uuid.UUID,
               fy_id: Optional[uuid.UUID], *,
               today: Optional[date] = None) -> dto.FinancialYear:
    """The FY a Masters read is for: ``fy_id`` if it is one of the company's
    (else ``FinancialYearNotFound``); omitted → the company's current FY (K1
    ``books.current_fy_id``; with no open FY, the latest one). No FY at all →
    ``NoFinancialYear``."""
    if fy_id is not None:
        fy = fy_repo.get(fy_id)
        if fy is None or fy.company_id != company_id:     # RLS-hidden → None
            raise FinancialYearNotFound("Financial year not found")
        return fy
    rows = fy_repo.list_for_company(company_id)
    if not rows:
        raise NoFinancialYear(NO_FY_MESSAGE)
    current = books_status(rows, today or date.today())["current_fy_id"]
    if current is not None:
        return next(f for f in rows if str(f.id) == current)
    return max(rows, key=lambda f: f.start_date)


def _nets(rows) -> Dict[uuid.UUID, object]:
    return {b.ledger_id: quantize_money(b.debit_total - b.credit_total)
            for b in rows}


def figures(entry_repo: LedgerEntryRepo, fy_id: uuid.UUID, *,
            ledger_ids: Optional[Collection[uuid.UUID]] = None
            ) -> Dict[uuid.UUID, LedgerFigures]:
    """``{ledger_id: LedgerFigures}`` for every ledger with entries in the FY
    (two aggregate queries). Ledgers absent from the map are at zero."""
    opening = _nets(entry_repo.balances(fy_id, opening=True,
                                        ledger_ids=ledger_ids))
    closing = _nets(entry_repo.balances(fy_id, ledger_ids=ledger_ids))
    return {lid: LedgerFigures(opening_net=opening.get(lid, ZERO),
                               closing_net=closing.get(lid, ZERO))
            for lid in set(opening) | set(closing)}


def usage(ledger_repo: LedgerRepo, company_id: uuid.UUID, *,
          ledger_ids: Optional[Collection[uuid.UUID]] = None
          ) -> Dict[uuid.UUID, LedgerUsage]:
    """``{ledger_id: LedgerUsage}`` (entries in ANY FY; voucher lines incl.
    drafts) in one query."""
    return ledger_repo.usage(company_id, ledger_ids=ledger_ids)


def fmt_net(value) -> str:
    """A signed 2-dp string; never ``-0.00``."""
    q = quantize_money(value)
    return str(q if q != ZERO else ZERO)
