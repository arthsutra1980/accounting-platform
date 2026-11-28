"""Port: monthly financial periods (Phase C3, ADR-0025 #6).

Tenant-data under RLS. A financial year owns 12 monthly periods (``month`` =
1..12 from the FY start). Posting resolves the period for an entry's month and
refuses a write into a ``locked`` one; FY close locks all 12. ``ensure`` is the
find-or-create used on the posting path (periods are normally pre-seeded at FY
create, but ensure keeps posting robust if one is missing), mirroring the
numbering repo's find-or-create of its series row.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional, Protocol

from .dto import FinancialPeriod


class FinancialPeriodRepo(Protocol):
    def get(self, period_id: uuid.UUID) -> Optional[FinancialPeriod]: ...

    def find(self, fy_id: uuid.UUID,
             month: int) -> Optional[FinancialPeriod]:
        """The period for this (fy, month), or None."""
        ...

    def list_for_fy(self, fy_id: uuid.UUID) -> List[FinancialPeriod]:
        """All periods of a FY, ordered by month."""
        ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               fy_id: uuid.UUID, month: int,
               status: str = "open") -> FinancialPeriod: ...

    def ensure(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               fy_id: uuid.UUID, month: int) -> FinancialPeriod:
        """Find-or-create (open) the period for (fy, month). Used on the posting
        path so a missing period never crashes a post; normally a no-op find
        because FY create seeds all 12."""
        ...

    def set_status(self, period_id: uuid.UUID, *, status: str,
                   locked_by: Optional[uuid.UUID] = None,
                   locked_at: Optional[datetime] = None) -> FinancialPeriod:
        """Lock or unlock a period (records who/when on lock)."""
        ...
