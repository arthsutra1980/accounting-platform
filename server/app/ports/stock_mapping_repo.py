"""Port: stock item mappings (plan 0012b, ADR-0031).

Tenant-data under RLS. A mapping resolves an invoice-line description key to a
stock item, or to "not a stock item" (``stock_item_id`` None), company-wide
(``party_id`` None) or for one party. A mutable master; every write is audited
by the service.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import List, Optional, Protocol

from .dto import StockMapping


@dataclass(frozen=True)
class UpsertResult:
    """``before`` is the row as it was (None when newly inserted); ``changed``
    is False when the row already pointed at the same target (nothing written)."""

    mapping: StockMapping
    before: Optional[StockMapping]
    changed: bool


class StockMappingRepo(Protocol):
    def get(self, mapping_id: uuid.UUID) -> Optional[StockMapping]: ...

    def find(self, company_id: uuid.UUID, party_id: Optional[uuid.UUID],
             description_key: str) -> Optional[StockMapping]:
        """The row for exactly this scope (party_id None → company-wide)."""
        ...

    def list_for_company(self, company_id: uuid.UUID, *,
                         stock_item_id: Optional[uuid.UUID] = None,
                         not_stock: bool = False,
                         party_id: Optional[uuid.UUID] = None
                         ) -> List[StockMapping]:
        """All rows (one query), optionally filtered; ordered by key then
        company-wide first."""
        ...

    def list_for_item(self, item_id: uuid.UUID) -> List[StockMapping]: ...

    def upsert(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               party_id: Optional[uuid.UUID], description_key: str,
               stock_item_id: Optional[uuid.UUID],
               source_document_id: Optional[uuid.UUID],
               actor_user_id: Optional[uuid.UUID]) -> UpsertResult:
        """``INSERT … ON CONFLICT … DO UPDATE`` on the scope's partial unique
        index — concurrent calls on one key leave exactly one row. An existing
        row with the same target is left untouched (``changed=False``)."""
        ...

    def delete(self, mapping_id: uuid.UUID) -> bool: ...
