"""Port: financial years (accounting engine masters-lite — Phase C0).

Tenant-data: every method runs under the request's RLS context (set by
``tenant_context``), so reads/writes are already scoped to the active org +
company by Postgres. ``org_id`` / ``company_id`` are still passed on create so
the row is written for the active tenant and the RLS ``WITH CHECK`` is satisfied.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import List, Optional, Protocol

from .dto import FinancialYear


class FinancialYearRepo(Protocol):
    def get(self, fy_id: uuid.UUID) -> Optional[FinancialYear]: ...

    def find_by_label(self, company_id: uuid.UUID,
                      label: str) -> Optional[FinancialYear]:
        """The FY with this label (e.g. "2026-27") for the company, if any."""
        ...

    def find_for_date(self, company_id: uuid.UUID,
                      on: date) -> List[FinancialYear]:
        """Every FY of the company whose inclusive ``[start_date, end_date]``
        contains ``on``. A list because overlap is not forbidden; the caller
        (``services.fy_resolver``) decides what zero or several mean."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[FinancialYear]: ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               start_date: date, end_date: date, label: str,
               status: str = "open") -> FinancialYear: ...

    def lock(self, fy_id: uuid.UUID) -> None:
        """Row-lock the FY until the transaction ends."""
        ...

    def set_status(self, fy_id: uuid.UUID, status: str) -> FinancialYear:
        """Change a FY's lifecycle status (``open|closed|locked`` — ADR-0025 #6).
        FY close moves it to ``closed`` (periods locked, opening regenerable);
        a final lock moves it to ``locked`` (opening fixed)."""
        ...
