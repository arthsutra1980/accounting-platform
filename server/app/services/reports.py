"""The three read-only reports (plan 0014, ADR-0033): Day Book, Profit & Loss,
Balance Sheet.

Everything is computed here from the posted journal (``ledger_entries``, one FY)
plus the computed closing stock (P4); the rules are the pure
``app.domain.reports`` and the stock value is the one FY close uses
(``stock_valuation``). Nothing writes.

The number of statements does not depend on the number of ledgers, vouchers or
items: Day Book 2; Balance sheet ≤ 6; P&L ≤ 8 (a mid-year range reads balances
and stock twice).

Dates arrive as raw query strings and are resolved against the given FY
(``QueryInputError`` → 422). A corrupt journal raises ``ReportIntegrityError``
(→ 500). ORM-free (P3); runs in the request's RLS-scoped transaction.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from app.domain import coa, ledger_kind
from app.domain import reports as rules
from app.domain.money import ZERO
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.company_repo import CompanyRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.stock_repo import StockRepo
from app.services import fy_dates
from app.services import stock_valuation as sv

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 500
_MAX_OFFSET = 2 ** 62


@dataclass(frozen=True)
class ReportPorts:
    entry_repo: LedgerEntryRepo
    ledger_repo: LedgerRepo
    group_repo: AccountGroupRepo
    stock_repo: StockRepo
    company_repo: CompanyRepo


@dataclass(frozen=True)
class DayBookVoucher:
    id: uuid.UUID
    number: Optional[str]
    date: date
    type_code: str
    type_name: str
    status: str
    role: str
    party: Optional[str]
    parties: int
    narration: Optional[str]
    amount: Decimal
    reversed_by: Optional[uuid.UUID]
    reverses: Optional[uuid.UUID]
    cancelled_by: Optional[uuid.UUID]
    invoice_no: Optional[str] = None
    party_gstin: Optional[str] = None


@dataclass(frozen=True)
class DayBook:
    fy_id: uuid.UUID
    date_from: date
    date_to: date
    q: Optional[str]
    include_cancelled: bool
    page: int
    page_size: int
    count: int
    total: Decimal
    vouchers: List[DayBookVoucher]


@dataclass(frozen=True)
class NotCounted:
    """An item below zero: it counts ₹0 in the stock value."""

    stock_item_id: uuid.UUID
    name: str
    close_qty: Decimal


@dataclass(frozen=True)
class ProfitAndLossReport:
    fy_id: uuid.UUID
    date_from: date
    date_to: date
    statement: rules.ProfitAndLoss
    stock_tracking: bool
    stock_not_counted: List[NotCounted]


@dataclass(frozen=True)
class BalanceSheetReport:
    fy_id: uuid.UUID
    as_of: date
    sheet: rules.BalanceSheet
    stock_tracking: bool
    stock_not_counted: List[NotCounted]


# --- day book (R1) --------------------------------------------------------------------
def day_book(*, entry_repo: LedgerEntryRepo, fy: dto.FinancialYear,
             date_from: Optional[str] = None, date_to: Optional[str] = None,
             q: Optional[str] = None, include_cancelled: bool = True,
             page: int = 1, page_size: int = DEFAULT_PAGE_SIZE,
             today: Optional[date] = None) -> DayBook:
    """One page of vouchers + ``count`` / ``total`` over the whole filtered
    set (two statements). The search text is never put into an error."""
    start, end = fy_dates.resolve_range(fy, date_from, date_to, today=today)
    if page < 1 or (page - 1) * page_size > _MAX_OFFSET:
        raise fy_dates.QueryInputError("page is out of range")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise fy_dates.QueryInputError(
            f"page_size must be from 1 to {MAX_PAGE_SIZE}")
    text = (q or "").strip() or None
    if text is not None and "\x00" in text:
        raise fy_dates.QueryInputError("q has a character that can't be used")
    which = dict(date_from=start, date_to=end, q=text,
                 include_cancelled=include_cancelled)
    count, total = entry_repo.day_book_totals(fy.id, **which)
    rows = entry_repo.day_book_rows(fy.id, limit=page_size,
                                    offset=(page - 1) * page_size, **which)
    vouchers = [DayBookVoucher(
        id=r.voucher_id, number=r.number, date=r.entry_date,
        type_code=r.type_code, type_name=r.type_name, status=r.status,
        role=rules.voucher_role(status=r.status,
                                is_cancel_contra=r.is_cancel_contra,
                                reverses=r.reverses),
        party=r.party_name, parties=r.parties, narration=r.narration,
        amount=rules.money(r.amount), reversed_by=r.reversed_by,
        reverses=r.reverses, cancelled_by=r.cancelled_by,
        invoice_no=r.invoice_no, party_gstin=r.party_gstin) for r in rows]
    return DayBook(
        fy_id=fy.id, date_from=start, date_to=end, q=text,
        include_cancelled=include_cancelled, page=page, page_size=page_size,
        count=count, total=rules.money(total), vouchers=vouchers)


# --- shared reads ------------------------------------------------------------------------
def _nets(entry_repo: LedgerEntryRepo, fy_id: uuid.UUID,
          as_of: date) -> Dict[uuid.UUID, Decimal]:
    return {b.ledger_id: b.net
            for b in entry_repo.ledger_balances(fy_id, as_of=as_of)}


class _Chart:
    """The company's ledgers and account groups, read once (two statements)."""

    def __init__(self, ports: ReportPorts, company_id: uuid.UUID) -> None:
        self.ledgers = ledger_kind.by_id(
            ports.ledger_repo.list_for_company(company_id))
        self.groups = ledger_kind.by_id(
            ports.group_repo.list_for_company(company_id))
        self._by_name = {g.name: g for g in self.groups.values()}
        self.stock = next((x for x in self.ledgers.values()
                           if x.code == coa.CODE_STOCK_IN_HAND), None)

    def ledger_net(self, ledger_id: uuid.UUID, net: Decimal) -> rules.LedgerNet:
        led = self.ledgers.get(ledger_id)
        group = self.groups.get(led.account_group_id) if led else None
        if group is None:
            raise rules.ReportIntegrityError(
                "a ledger in the journal has no ledger or account group")
        names = ledger_kind.group_lineage(group, self.groups.get)
        path = tuple(rules.Group(id=g.id, name=g.name, nature=g.nature)
                     for g in (self._by_name[n] for n in reversed(names)))
        return rules.LedgerNet(
            ledger_id=led.id, name=led.name, code=led.code, net=net,
            path=path, is_party=led.party_id is not None)

    def ledger_nets(self, nets: Dict[uuid.UUID, Decimal]
                    ) -> List[rules.LedgerNet]:
        return [self.ledger_net(i, n) for i, n in nets.items()]

    def stock_net(self, nets: Dict[uuid.UUID, Decimal]) -> Decimal:
        return nets.get(self.stock.id, ZERO) if self.stock else ZERO


def _stock_at(stock_repo: StockRepo, fy: dto.FinancialYear,
              as_of: date) -> Tuple[Decimal, List[NotCounted]]:
    """Closing stock value at ``as_of`` and the items counted ₹0 for being
    below zero (one statement, two when there are such items)."""
    vals = sv.stock_valuation(stock_repo, fy, as_of)
    below = sv.not_counted(vals)
    out: List[NotCounted] = []
    if below:
        items = stock_repo.get_items([iid for iid, _ in below])
        out = sorted(
            (NotCounted(stock_item_id=iid, name=items[iid].name, close_qty=qty)
             for iid, qty in below),
            key=lambda x: (x.name.casefold(), str(x.stock_item_id)))
    return sv.counted_value(vals), out


def _stock_tracking(ports: ReportPorts, company_id: uuid.UUID) -> bool:
    company = ports.company_repo.get(company_id)
    return bool(company is not None and company.stock_enabled)


def opening_stock(stock_repo: StockRepo, fy: dto.FinancialYear,
                  date_from: date, stock_ledger_net: Decimal) -> Decimal:
    """The opening stock of a P&L range (D3). From the FY start it is the
    Stock-in-Hand ledger's journal net (only opening vouchers touch it); later,
    the closing stock value of the day before, so consecutive ranges add up."""
    if date_from == fy.start_date:
        return stock_ledger_net
    return sv.closing_stock_value(stock_repo, fy,
                                  date_from - timedelta(days=1))


# --- profit and loss (R2) -----------------------------------------------------------------
def profit_and_loss(*, ports: ReportPorts, company_id: uuid.UUID,
                    fy: dto.FinancialYear, date_from: Optional[str] = None,
                    date_to: Optional[str] = None,
                    today: Optional[date] = None) -> ProfitAndLossReport:
    """R2. Range balances are the balances at ``to`` less those the day before
    ``from`` (when ``from`` is after the FY start)."""
    start, end = fy_dates.resolve_range(fy, date_from, date_to, today=today)
    nets = _nets(ports.entry_repo, fy.id, end)
    if start > fy.start_date:
        before = _nets(ports.entry_repo, fy.id, start - timedelta(days=1))
        for ledger_id, net in before.items():
            nets[ledger_id] = nets.get(ledger_id, ZERO) - net
    chart = _Chart(ports, company_id)
    closing, below = _stock_at(ports.stock_repo, fy, end)
    statement = rules.profit_and_loss(
        chart.ledger_nets(nets),
        opening_stock=opening_stock(ports.stock_repo, fy, start,
                                    chart.stock_net(nets)),
        closing_stock=closing)
    return ProfitAndLossReport(
        fy_id=fy.id, date_from=start, date_to=end, statement=statement,
        stock_tracking=_stock_tracking(ports, company_id),
        stock_not_counted=below)


# --- balance sheet (R3) ------------------------------------------------------------------------
def balance_sheet(*, ports: ReportPorts, company_id: uuid.UUID,
                  fy: dto.FinancialYear, as_of: Optional[str] = None,
                  today: Optional[date] = None) -> BalanceSheetReport:
    """R3: balances from the FY start (opening voucher included) to ``as_of``,
    with closing stock in place of the Stock-in-Hand ledger and the profit for
    the period computed from the same rows."""
    day = fy_dates.resolve_as_of(fy, as_of, today=today)
    nets = _nets(ports.entry_repo, fy.id, day)
    chart = _Chart(ports, company_id)
    closing, below = _stock_at(ports.stock_repo, fy, day)
    stock_ledger = (None if chart.stock is None else
                    chart.ledger_net(chart.stock.id, chart.stock_net(nets)))
    sheet = rules.balance_sheet(chart.ledger_nets(nets), closing_stock=closing,
                                stock_ledger=stock_ledger)
    return BalanceSheetReport(
        fy_id=fy.id, as_of=day, sheet=sheet,
        stock_tracking=_stock_tracking(ports, company_id),
        stock_not_counted=below)
