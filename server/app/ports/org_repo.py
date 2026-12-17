"""Port: organizations (tenant roots, identity plane — ADR-0016)."""
from __future__ import annotations

from typing import List, Optional, Protocol
import uuid

from .dto import Org


class OrgRepo(Protocol):
    def get(self, org_id: uuid.UUID) -> Optional[Org]: ...

    def create(self, *, name: str, org_type: str = "business",
               pan: Optional[str] = None, address: Optional[str] = None) -> Org: ...

    def list_for_user(self, user_id: uuid.UUID) -> List[Org]:
        """Orgs the user holds any (active) membership in."""
        ...

    def suspend(self, org_id: uuid.UUID, *, by: Optional[uuid.UUID],
                reason: str) -> Org:
        """Status ``suspended`` plus when / who / why (plan 0023 AC3)."""
        ...

    def reactivate(self, org_id: uuid.UUID) -> Org:
        """Back to ``active``; clear the three suspension fields."""
        ...
