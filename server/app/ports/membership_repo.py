"""Port: memberships (user × org × company? × role — ADR-0016/0017).

The access graph. ``company_id=None`` rows are org-scoped (admin over all
companies). Status flows invited → active (on invite accept) → revoked (soft
deactivate, ADR-0017).
"""
from __future__ import annotations

from typing import List, Optional, Protocol
import uuid

from .dto import Membership


class MembershipRepo(Protocol):
    def get(self, membership_id: uuid.UUID) -> Optional[Membership]: ...

    def create(self, *, user_id: uuid.UUID, org_id: uuid.UUID,
               company_id: Optional[uuid.UUID], role: str,
               status: str = "active") -> Membership: ...

    def list_for_user(self, user_id: uuid.UUID,
                      status: Optional[str] = None) -> List[Membership]:
        """All of a user's memberships, optionally filtered by status."""
        ...

    def list_for_org(self, org_id: uuid.UUID) -> List[Membership]:
        """Every membership in an org (the Users & access list)."""
        ...

    def list_for_user_in_org(self, user_id: uuid.UUID,
                             org_id: uuid.UUID) -> List[Membership]: ...

    def activate_for_user_in_org(self, user_id: uuid.UUID,
                                 org_id: uuid.UUID) -> List[Membership]:
        """Flip a user's ``invited`` memberships in an org to ``active`` (accept)."""
        ...

    def set_status(self, membership_id: uuid.UUID, status: str) -> Membership: ...

    def reassign(self, membership_id: uuid.UUID, *, role: Optional[str] = None,
                 company_id: Optional[uuid.UUID] = None) -> Membership:
        """Change a membership's role and/or company (admin reassignment)."""
        ...
