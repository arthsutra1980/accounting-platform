"""Port: server-side sessions (ADR-0015).

Sessions are server-side (not JWTs) specifically so an admin revoke can destroy
them instantly (``destroy_all_for_user``). A session carries the signed-in user
and the **active org + active company** (both switchable — the company replaces
Phase-0's process-global active client). The opaque session id travels in a
signed httpOnly cookie; this port owns the server-side state.

Adapter: ``app.adapters.sessions.redis_session_store.RedisSessionStore`` (P3).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import List, Optional, Protocol


@dataclass(frozen=True)
class SessionData:
    """What a session holds. Ids are real UUIDs; the active context may be unset
    immediately after sign-in (before the user has an org/company)."""

    session_id: str
    user_id: uuid.UUID
    active_org_id: Optional[uuid.UUID] = None
    active_company_id: Optional[uuid.UUID] = None


class SessionStore(Protocol):
    def create(self, *, user_id: uuid.UUID,
               active_org_id: Optional[uuid.UUID] = None,
               active_company_id: Optional[uuid.UUID] = None) -> SessionData:
        """Create a session and return it (with its new ``session_id``)."""
        ...

    def get(self, session_id: str) -> Optional[SessionData]:
        """Resolve a session id to its data, or None if missing/expired."""
        ...

    def set_active(self, session_id: str, *,
                   active_org_id: Optional[uuid.UUID] = None,
                   active_company_id: Optional[uuid.UUID] = None) -> Optional[SessionData]:
        """Update the active org/company on a session (org/company switch)."""
        ...

    def destroy(self, session_id: str) -> None:
        """Destroy one session (logout)."""
        ...

    def destroy_all_for_user(self, user_id: uuid.UUID) -> int:
        """Destroy every session for a user (admin revoke). Returns the count."""
        ...

    def list_for_user(self, user_id: uuid.UUID) -> List[str]:
        """Live session ids for a user (introspection/tests)."""
        ...
