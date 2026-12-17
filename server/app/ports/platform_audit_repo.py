"""Port: platform-admin audit log (plan 0023 AC1). Identity plane, append-only:
there is deliberately no update or delete."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional, Protocol, Tuple

from .dto import PlatformAuditLog


class PlatformAuditRepo(Protocol):
    def record(self, *, actor_user_id: Optional[uuid.UUID], actor_label: str,
               action: str, target_type: str, target_id: uuid.UUID,
               reason: Optional[str] = None,
               before: Optional[dict] = None,
               after: Optional[dict] = None) -> PlatformAuditLog: ...

    def list(self, *, target_type: Optional[str] = None,
             target_id: Optional[uuid.UUID] = None,
             actor_user_id: Optional[uuid.UUID] = None,
             action: Optional[str] = None,
             since: Optional[datetime] = None,
             until: Optional[datetime] = None,
             limit: int = 50,
             offset: int = 0) -> Tuple[List[PlatformAuditLog], int]:
        """Newest first; returns (the page, the total matching)."""
        ...
