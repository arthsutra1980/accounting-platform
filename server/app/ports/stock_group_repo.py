"""Port: stock groups (plan 0015, ADR-0035). Tenant-data under RLS."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Dict, List, Optional, Protocol

from .dto import StockGroup


class DuplicateStockGroupName(ValueError):
    """Another group of the company already has this name (case-insensitive)."""


class StockGroupInUse(ValueError):
    """The group still has items or sub-groups."""


class StockGroupRepo(Protocol):
    def lock_company(self, company_id: uuid.UUID) -> None:
        """Hold the company row until the transaction ends, so group writes in
        one company run one at a time."""
        ...

    def get(self, group_id: uuid.UUID) -> Optional[StockGroup]: ...

    def list_for_company(self, company_id: uuid.UUID) -> List[StockGroup]:
        """All groups, ordered by name case-insensitively."""
        ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               parent_id: Optional[uuid.UUID], name: str,
               hsn_sac: Optional[str], gst_rate: Optional[Decimal],
               created_by: Optional[uuid.UUID],
               cess_rate: Optional[Decimal] = None) -> StockGroup:
        """Raises ``DuplicateStockGroupName``."""
        ...

    def update(self, group_id: uuid.UUID, changes: dict) -> StockGroup:
        """Apply ``changes`` (column → value). Raises
        ``DuplicateStockGroupName``."""
        ...

    def delete(self, group_id: uuid.UUID) -> None:
        """Raises ``StockGroupInUse`` if referenced."""
        ...

    def item_counts(self, company_id: uuid.UUID) -> Dict[uuid.UUID, int]:
        """``{group_id: items directly in it}`` (one query)."""
        ...
