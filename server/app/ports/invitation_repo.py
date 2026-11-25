"""Port: worker invitations (identity plane — ADR-0017).

Only the SHA-256 ``token_hash`` is persisted; the single-use token is emailed
once and never stored. ``grants`` is the intended (company_id, role) set.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Protocol
import uuid

from .dto import Invitation


class InvitationRepo(Protocol):
    def get(self, invitation_id: uuid.UUID) -> Optional[Invitation]: ...

    def get_by_token_hash(self, token_hash: str) -> Optional[Invitation]: ...

    def list_for_org(self, org_id: uuid.UUID) -> List[Invitation]: ...

    def list_by_email(self, email: str,
                      status: Optional[str] = None) -> List[Invitation]:
        """Invitations addressed to an email (case-insensitive), optionally by
        status — used to auto-accept on login and to reject duplicates."""
        ...

    def find_pending(self, org_id: uuid.UUID,
                     email: str) -> Optional[Invitation]:
        """A still-pending invitation for (org, email), if any (dedup check)."""
        ...

    def create(self, *, org_id: uuid.UUID, email: str, grants: list,
               token_hash: str, expires_at: datetime,
               invited_by: Optional[uuid.UUID]) -> Invitation: ...

    def set_status(self, invitation_id: uuid.UUID, status: str) -> Invitation: ...

    def rotate_token(self, invitation_id: uuid.UUID, *, token_hash: str,
                     expires_at: datetime) -> Invitation:
        """Regenerate the token + expiry on resend (old token dies)."""
        ...
