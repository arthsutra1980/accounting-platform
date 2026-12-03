"""Report rules (plan 0014 D5/D9, contract R1–R3) — pure, no ORM, no I/O (P3/P4).

  * ``classify`` — a ledger's section, from its ROOT account group's nature
    (income / expense roots are split by name); never from a ledger name;
  * ``natural`` — a Dr-positive net in the root nature's own sign (income,
    liability and equity: Cr − Dr; expense and asset: Dr − Cr);
  * ``profit_and_loss`` — the R2 sections, formulas and margins;
  * ``balance_sheet`` — the R3 tree: a negative ledger moves to the other side,
    closing stock replaces the Stock-in-Hand journal net, totals and status;
  * ``voucher_role`` — the R1 ``role``.

Both statements first check the trial-balance invariant (Σ ledger nets = 0)
and raise ``ReportIntegrityError`` on a corrupt journal.

All money is ``Decimal`` (ADR-0021).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from . import coa
from .money import ZERO, quantize_money

# --- sections --------------------------------------------------------------------
ASSETS = "assets"
LIABILITIES = "liabilities"
EQUITY = "equity"
REVENUE = "revenue"
DIRECT_INCOMES = "direct_incomes"
PURCHASES = "purchases"
DIRECT_EXPENSES = "direct_expenses"
OTHER_INCOMES = "other_incomes"
INDIRECT_EXPENSES = "indirect_expenses"

BALANCE_SECTIONS = (ASSETS, LIABILITIES, EQUITY)
PNL_SECTIONS = (REVENUE, DIRECT_INCOMES, PURCHASES, DIRECT_EXPENSES,
                OTHER_INCOMES, INDIRECT_EXPENSES)

_BY_NATURE = {coa.NATURE_ASSET: ASSETS, coa.NATURE_LIABILITY: LIABILITIES,
              coa.NATURE_EQUITY: EQUITY}
# root name -> (the nature it must have, section)
_INCOME_ROOTS = {coa.GRP_SALES: REVENUE, coa.GRP_DIRECT_INCOMES: DIRECT_INCOMES,
                 coa.GRP_INDIRECT_INCOMES: OTHER_INCOMES}
_EXPENSE_ROOTS = {coa.GRP_PURCHASE: PURCHASES,
                  coa.GRP_DIRECT_EXPENSES: DIRECT_EXPENSES,
                  coa.GRP_INDIRECT_EXPENSES: INDIRECT_EXPENSES}
_CREDIT_NATURES = (coa.NATURE_INCOME, coa.NATURE_LIABILITY, coa.NATURE_EQUITY)

SOURCE_JOURNAL = "journal"
SOURCE_STOCK = "stock_items"

ROLE_NORMAL = "normal"
ROLE_CANCELLED = "cancelled"
ROLE_CANCEL_CONTRA = "cancel_contra"
ROLE_REVERSAL = "reversal"

_PCT = Decimal("0.01")
_GROUP_RANK = {g.name: i for i, g in enumerate(coa.DEFAULT_GROUPS)}


class ReportIntegrityError(RuntimeError):
    """The journal or chart of accounts is corrupt, so no report can be
    produced (→ 500). Messages carry no tenant data."""


# --- inputs ------------------------------------------------------------------------
@dataclass(frozen=True)
class Group:
    id: uuid.UUID
    name: str
    nature: str


@dataclass(frozen=True)
class LedgerNet:
    """One ledger with its journal net over the scope (Dr positive) and its
    account groups from the root down to its own group."""

    ledger_id: uuid.UUID
    name: str
    code: Optional[str]
    net: Decimal
    path: Tuple[Group, ...]
    is_party: bool = False

    @property
    def root(self) -> Group:
        return self.path[0]


# --- classification ---------------------------------------------------------------
def classify(root_name: str, root_nature: str) -> str:
    """The section of every ledger under this root group (D5)."""
    if root_nature in _BY_NATURE:
        return _BY_NATURE[root_nature]
    if root_nature == coa.NATURE_INCOME:
        return _INCOME_ROOTS.get(root_name, OTHER_INCOMES)
    if root_nature == coa.NATURE_EXPENSE:
        return _EXPENSE_ROOTS.get(root_name, INDIRECT_EXPENSES)
    raise ReportIntegrityError("an account group has an unknown nature")


def natural(net: Decimal, nature: str) -> Decimal:
    """A Dr-positive ``net`` in ``nature``'s own sign."""
    return money(-net if nature in _CREDIT_NATURES else net)


def money(value: Decimal) -> Decimal:
    """2 dp, never ``-0.00``."""
    q = quantize_money(value)
    return q if q != ZERO else ZERO


def check_integrity(ledgers: Sequence[LedgerNet]) -> None:
    """The trial-balance invariant: all ledger nets of a scope add up to 0."""
    if sum((x.net for x in ledgers), ZERO) != ZERO:
        raise ReportIntegrityError("the journal does not balance")


def _name_key(row) -> tuple:
    return (row.name.casefold(), row.name, str(row.ledger_id))


# --- profit and loss -----------------------------------------------------------------
@dataclass(frozen=True)
class LedgerAmount:
    ledger_id: uuid.UUID
    name: str
    code: Optional[str]
    amount: Decimal


@dataclass(frozen=True)
class Section:
    total: Decimal
    ledgers: List[LedgerAmount]


@dataclass(frozen=True)
class ProfitAndLoss:
    revenue: Section
    direct_incomes: Section
    opening_stock: Decimal
    purchases: Section
    direct_expenses: Section
    closing_stock: Decimal
    cogs: Decimal
    gross_profit: Decimal
    other_incomes: Section
    indirect_expenses: Section
    net_profit: Decimal
    gross_margin_pct: Optional[Decimal]
    net_margin_pct: Optional[Decimal]


def margin_pct(amount: Decimal, revenue: Decimal) -> Optional[Decimal]:
    """``amount / revenue × 100`` HALF_UP to 2 dp; None when revenue ≤ 0."""
    if revenue <= ZERO:
        return None
    pct = (amount * 100 / revenue).quantize(_PCT, rounding=ROUND_HALF_UP)
    return pct if pct != ZERO else ZERO


def profit_and_loss(ledgers: Sequence[LedgerNet], *, opening_stock: Decimal,
                    closing_stock: Decimal) -> ProfitAndLoss:
    """R2 from the range's ledger nets (every ledger, balance-sheet ones too —
    the integrity guard needs them) and the two stock values."""
    check_integrity(ledgers)
    rows: Dict[str, List[LedgerAmount]] = {s: [] for s in PNL_SECTIONS}
    for led in sorted(ledgers, key=_name_key):
        section = classify(led.root.name, led.root.nature)
        if section in BALANCE_SECTIONS:
            continue
        amount = natural(led.net, led.root.nature)
        if amount != ZERO:
            rows[section].append(LedgerAmount(
                ledger_id=led.ledger_id, name=led.name, code=led.code,
                amount=amount))
    sec = {s: Section(total=money(sum((r.amount for r in v), ZERO)), ledgers=v)
           for s, v in rows.items()}
    opening, closing = money(opening_stock), money(closing_stock)
    cogs = money(opening + sec[PURCHASES].total + sec[DIRECT_EXPENSES].total
                 - closing)
    revenue = sec[REVENUE].total
    gross = money(revenue + sec[DIRECT_INCOMES].total - cogs)
    net = money(gross + sec[OTHER_INCOMES].total
                - sec[INDIRECT_EXPENSES].total)
    return ProfitAndLoss(
        revenue=sec[REVENUE], direct_incomes=sec[DIRECT_INCOMES],
        opening_stock=opening, purchases=sec[PURCHASES],
        direct_expenses=sec[DIRECT_EXPENSES], closing_stock=closing,
        cogs=cogs, gross_profit=gross, other_incomes=sec[OTHER_INCOMES],
        indirect_expenses=sec[INDIRECT_EXPENSES], net_profit=net,
        gross_margin_pct=margin_pct(gross, revenue),
        net_margin_pct=margin_pct(net, revenue))


# --- balance sheet ---------------------------------------------------------------------
@dataclass(frozen=True)
class SheetLedger:
    ledger_id: uuid.UUID
    name: str
    code: Optional[str]
    amount: Decimal
    is_party: bool
    source: str


@dataclass(frozen=True)
class SheetGroup:
    group_id: uuid.UUID
    name: str
    moved: bool
    amount: Decimal                 # includes the children
    party_total: Decimal            # Σ of this node's own is_party ledgers
    ledgers: List[SheetLedger]
    children: List["SheetGroup"]


@dataclass(frozen=True)
class Side:
    total: Decimal
    groups: List[SheetGroup]


@dataclass(frozen=True)
class BalanceSheet:
    assets: Side
    liabilities: Side
    equity: Side
    current_profit: Decimal
    closing_stock: Decimal
    equity_and_liabilities_total: Decimal
    balanced: bool
    difference: Decimal
    opening_difference: Decimal


# A negative ledger moves across the sheet. Equity has nothing opposite it on
# its own side, so a debit balance there is an asset-side line.
_OPPOSITE = {ASSETS: LIABILITIES, LIABILITIES: ASSETS, EQUITY: ASSETS}


class _Node:
    def __init__(self, group: Group) -> None:
        self.group = group
        self.ledgers: List[SheetLedger] = []
        self.children: Dict[uuid.UUID, "_Node"] = {}


def _group_key(group: Group) -> tuple:
    """``DEFAULT_GROUPS`` order; unknown groups after, by name."""
    return (_GROUP_RANK.get(group.name, len(_GROUP_RANK)),
            group.name.casefold(), str(group.id))


def _build(nodes: Dict[uuid.UUID, _Node], *, moved: bool) -> List[SheetGroup]:
    out = []
    for node in sorted(nodes.values(), key=lambda n: _group_key(n.group)):
        ledgers = sorted(node.ledgers, key=_name_key)
        children = _build(node.children, moved=moved)
        out.append(SheetGroup(
            group_id=node.group.id, name=node.group.name, moved=moved,
            amount=money(sum((x.amount for x in ledgers), ZERO)
                         + sum((c.amount for c in children), ZERO)),
            party_total=money(sum((x.amount for x in ledgers if x.is_party),
                                  ZERO)),
            ledgers=ledgers, children=children))
    return out


def _side(own: Dict[uuid.UUID, _Node],
          moved: Dict[uuid.UUID, _Node]) -> Side:
    groups = _build(own, moved=False) + _build(moved, moved=True)
    return Side(total=money(sum((g.amount for g in groups), ZERO)),
                groups=groups)


def balance_sheet(ledgers: Sequence[LedgerNet], *, closing_stock: Decimal,
                  stock_ledger: Optional[LedgerNet]) -> BalanceSheet:
    """R3 from the cumulative ledger nets (FY start, opening voucher included,
    up to ``as_of``).

    ``stock_ledger`` is the company's STOCK_IN_HAND ledger (its ``net`` is not
    read here): its line shows ``closing_stock`` instead of the journal net.
    That journal net is the FY's opening stock, which is what current-year
    profit takes as opening — so the sheet balances by construction."""
    closing = money(closing_stock)
    opening = ZERO
    if stock_ledger is not None:
        opening = money(sum((x.net for x in ledgers
                             if x.ledger_id == stock_ledger.ledger_id), ZERO))
    current_profit = profit_and_loss(
        ledgers, opening_stock=opening, closing_stock=closing).net_profit

    own: Dict[str, Dict[uuid.UUID, _Node]] = {s: {} for s in BALANCE_SECTIONS}
    moved: Dict[str, Dict[uuid.UUID, _Node]] = {s: {} for s in BALANCE_SECTIONS}

    def place(side: str, led: LedgerNet, line: SheetLedger) -> None:
        # at most one level of children: anything deeper joins that child
        node = own[side].setdefault(led.root.id, _Node(led.root))
        if len(led.path) > 1:
            child = led.path[1]
            node = node.children.setdefault(child.id, _Node(child))
        node.ledgers.append(line)

    def line(led: LedgerNet, amount: Decimal, source: str) -> SheetLedger:
        return SheetLedger(ledger_id=led.ledger_id, name=led.name,
                           code=led.code, amount=amount, is_party=led.is_party,
                           source=source)

    opening_difference = ZERO
    for led in ledgers:
        section = classify(led.root.name, led.root.nature)
        if section not in BALANCE_SECTIONS:
            continue
        if stock_ledger is not None and led.ledger_id == stock_ledger.ledger_id:
            continue                                    # replaced below
        amount = natural(led.net, led.root.nature)
        if led.code == coa.CODE_OPENING_DIFF:
            opening_difference = natural(led.net, coa.NATURE_EQUITY)
        if amount > ZERO:
            place(section, led, line(led, amount, SOURCE_JOURNAL))
        elif amount < ZERO:
            group = led.path[-1]
            moved[_OPPOSITE[section]].setdefault(
                group.id, _Node(group)).ledgers.append(
                    line(led, -amount, SOURCE_JOURNAL))
    if closing != ZERO:
        if stock_ledger is None:
            raise ReportIntegrityError("the Stock-in-Hand ledger is missing")
        place(classify(stock_ledger.root.name, stock_ledger.root.nature),
              stock_ledger, line(stock_ledger, closing, SOURCE_STOCK))

    assets = _side(own[ASSETS], moved[ASSETS])
    liabilities = _side(own[LIABILITIES], moved[LIABILITIES])
    equity = _side(own[EQUITY], moved[EQUITY])
    total = money(liabilities.total + equity.total + current_profit)
    difference = money(assets.total - total)
    return BalanceSheet(
        assets=assets, liabilities=liabilities, equity=equity,
        current_profit=current_profit, closing_stock=closing,
        equity_and_liabilities_total=total, balanced=difference == ZERO,
        difference=difference, opening_difference=opening_difference)


# --- day book ------------------------------------------------------------------------------
def voucher_role(*, status: str, is_cancel_contra: bool,
                 reverses: Optional[uuid.UUID]) -> str:
    """The frozen R1 ``role`` (D7). A reversed original stays ``normal``."""
    if status == "cancelled":
        return ROLE_CANCELLED
    if is_cancel_contra:
        return ROLE_CANCEL_CONTRA
    if reverses is not None:
        return ROLE_REVERSAL
    return ROLE_NORMAL
