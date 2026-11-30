"""Port: the append-only audit trail (Phase C4, ERD AUDIT_LOGS).

``audit_logs`` is a log — this port exposes a single write (``record``, called
by the engine services when an action changes state) and reads for the audit
drill-down / history. There is deliberately no update or delete. Tenant-data
under RLS: ``record`` writes ``org_id`` + ``company_id`` so the RLS ``WITH
CHECK`` is satisfied; reads are already scoped to the active company.

``before`` / ``after`` are compact JSON-serialisable dicts (the services build
them from DTO snapshots — Decimals/dates/uuids rendered as strings), stored in
the JSONB columns. ``reason`` is required (enforced in the correction services,
not here) for a posted-voucher cancel/reverse.
"""
from __future__ import annotations

import uuid
from typing import List, Optional, Protocol

from .dto import AuditLog


class AuditLogRepo(Protocol):
    def record(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               actor_user_id: Optional[uuid.UUID], entity_type: str,
               entity_id: uuid.UUID, action: str,
               before: Optional[dict] = None, after: Optional[dict] = None,
               reason: Optional[str] = None) -> AuditLog:
        """Append one audit record for a state-changing engine action."""
        ...

    def list_for_company(self, company_id: uuid.UUID, *,
                         entity_type: Optional[str] = None,
                         entity_id: Optional[uuid.UUID] = None
                         ) -> List[AuditLog]:
        """Audit records for the active company, newest first — optionally
        filtered to one entity (its full change history)."""
        ...