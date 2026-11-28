"""Port: account groups (the chart-of-accounts tree — Phase C0).

Tenant-data under RLS (see ``financial_year_repo`` for the convention). Group
names are unique within a company; ``find_by_name`` is what makes the CoA seed
idempotent (find-or-create).
"""
from __future__ import annotations

import uuid
from typing import List, Optional, Protocol

from .dto import AccountGroup


class AccountGroupRepo(Protocol):
    def get(self, group_id: uuid.UUID) -> Optional[AccountGroup]: ...

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[AccountGroup]: ...

    def list_for_company(self, company_id: uuid.UUID) -> List[AccountGroup]: ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               nature: str, parent_id: Optional[uuid.UUID] = None,
               is_system: bool = False) -> AccountGroup: ...
