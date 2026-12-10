"""Port: stock items + the immutable stock journal (plan 0012, ADR-0030).

Tenant-data under RLS. Two halves:

  * the **items master** (``stock_items``) — create / edit / delete-while-unused,
    with row locks for the unit-change / delete / post races;
  * the **stock journal** (``stock_entries``) — append-only, one signed row per
    posted item line, written only by the posting engine inside the post
    transaction (the DB trigger rejects UPDATE/DELETE). Reads are aggregates
    (valuation, movements) — every quantity and value in the app is a sum over
    this table (P4). Rows are never netted or compacted (FIFO-ready).

Money/qty cross as ``Decimal`` (ADR-0021).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date as date_t
from decimal import Decimal
from typing import Collection, Dict, List, Optional, Protocol

from .dto import StockEntry, StockItem

_ZERO = Decimal("0")


class DuplicateStockItemName(ValueError):
    """Another item of the company already has this name (case-insensitive)."""


class StockItemInUse(ValueError):
    """A delete hit an item that item lines or stock entries reference."""


@dataclass(frozen=True)
class ItemLineInput:
    """One voucher item line as handed to ``VoucherRepo.create_draft`` (already
    validated + quantized). ``line_no`` is assigned from list order."""

    stock_item_id: uuid.UUID
    qty: Decimal
    unit: str
    rate: Decimal
    value: Decimal
    gst_rate: Optional[Decimal] = None
    is_contra: bool = False
    offsets_item_line_id: Optional[uuid.UUID] = None
    cess_rate: Optional[Decimal] = None      # plan 0018 E3


@dataclass(frozen=True)
class StockEntryInput:
    """One signed stock journal row to append (posting engine only)."""

    voucher_item_line_id: uuid.UUID
    stock_item_id: uuid.UUID
    kind: str
    qty: Decimal
    value: Decimal
    offsets_entry_id: Optional[uuid.UUID] = None


@dataclass(frozen=True)
class ItemTotals:
    """Per-item sums over one FY's rows (signed, as stored): ``sales_qty`` is
    the signed sum of ``kind='sales'`` rows (negative for net sales)."""

    stock_item_id: uuid.UUID
    open_qty: Decimal = _ZERO
    open_value: Decimal = _ZERO
    pur_qty: Decimal = _ZERO
    pur_value: Decimal = _ZERO
    sales_qty: Decimal = _ZERO
    sales_value: Decimal = _ZERO


@dataclass(frozen=True)
class MovementRow:
    """One posted, non-opening stock row with its voucher's header facts."""

    entry_date: date_t
    voucher_id: uuid.UUID
    voucher_number: Optional[str]
    voucher_type_name: str
    party_name: Optional[str]
    qty: Decimal
    value: Decimal
    is_contra: bool


class StockRepo(Protocol):
    # --- items ---------------------------------------------------------------
    def get_item(self, item_id: uuid.UUID) -> Optional[StockItem]: ...

    def get_items(self, item_ids: Collection[uuid.UUID]
                  ) -> Dict[uuid.UUID, StockItem]:
        """The items visible to this company among ``item_ids`` (one query)."""
        ...

    def list_items(self, company_id: uuid.UUID) -> List[StockItem]:
        """All items, ordered by name case-insensitively."""
        ...

    def create_item(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    name: str, unit: str, hsn_sac: Optional[str],
                    gst_rate: Decimal, reorder_level: Optional[Decimal],
                    created_by: Optional[uuid.UUID],
                    group_id: Optional[uuid.UUID] = None,
                    cess_rate: Optional[Decimal] = None) -> StockItem:
        """Raises ``DuplicateStockItemName`` on the lower(name) clash."""
        ...

    def update_item(self, item_id: uuid.UUID, changes: dict) -> StockItem:
        """Apply ``changes`` (column → value). Raises
        ``DuplicateStockItemName``."""
        ...

    def delete_item(self, item_id: uuid.UUID) -> bool:
        """Raises ``StockItemInUse`` if referenced."""
        ...

    def lock_items(self, item_ids: Collection[uuid.UUID], *,
                   exclusive: bool) -> None:
        """Row-lock items until the transaction ends: ``FOR UPDATE``
        (exclusive — unit change / delete) or ``FOR SHARE`` (post)."""
        ...

    def used_item_ids(self, company_id: uuid.UUID,
                      item_ids: Optional[Collection[uuid.UUID]] = None
                      ) -> set:
        """Ids of items referenced by any item line (drafts included) or
        stock entry (one query)."""
        ...

    # --- journal -------------------------------------------------------------
    def add_entries(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    fy_id: uuid.UUID, voucher_id: uuid.UUID,
                    entry_date: date_t,
                    entries: List[StockEntryInput]) -> List[StockEntry]:
        """Append the stock rows of one posted voucher (posting engine only)."""
        ...

    def entries_for_item_lines(self, line_ids: Collection[uuid.UUID]
                               ) -> Dict[uuid.UUID, StockEntry]:
        """``{voucher_item_line_id: entry}`` for these lines (one query)."""
        ...

    def entries_for_voucher(self, voucher_id: uuid.UUID) -> List[StockEntry]:
        ...

    def entries_for_item(self, item_id: uuid.UUID,
                         fy_id: uuid.UUID) -> List[StockEntry]:
        """Every row of one item in a FY, oldest first (lot reconstruction)."""
        ...

    def totals(self, fy_id: uuid.UUID, *, as_of: Optional[date_t] = None,
               item_ids: Optional[Collection[uuid.UUID]] = None
               ) -> List[ItemTotals]:
        """Per-item opening / purchase / sales sums over the FY's rows dated
        ``<= as_of`` — ONE aggregate statement. Items with no rows are absent."""
        ...

    def net_qty_before(self, item_id: uuid.UUID, fy_id: uuid.UUID,
                       before: date_t) -> Decimal:
        """Σ qty of the FY's rows dated strictly before ``before`` (opening
        rows included) — the movements opening row."""
        ...

    def movements(self, item_id: uuid.UUID, fy_id: uuid.UUID, *,
                  date_from: date_t, date_to: date_t,
                  limit: int) -> List[MovementRow]:
        """The item's rows in the FY dated ``date_from..date_to``, EXCLUDING
        opening-kind rows, ordered by date, voucher posted_at, line; at most
        ``limit`` (one query)."""
        ...
