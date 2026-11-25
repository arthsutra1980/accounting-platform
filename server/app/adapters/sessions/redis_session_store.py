"""Redis adapter for the ``SessionStore`` port (ADR-0015).

Two keys per session:
  ``sess:{sid}``   → JSON blob (user + active org/company), with the session TTL.
  ``usess:{uid}``  → a SET of that user's live session ids, for instant revoke.

TTL is sliding: every ``get`` refreshes it, so an active user is not logged out
mid-work, while an idle session expires. ``destroy_all_for_user`` reads the set
and deletes every session in one shot — the mechanism behind admin-revoke taking
effect on the user's very next request.

The client is injected (``deps.py`` builds it from ``REDIS_URL``); tests inject a
``fakeredis`` client, which is wire-compatible. Values are decoded to ``str``
(``decode_responses=True`` on the client).
"""
from __future__ import annotations

import json
import secrets
import uuid
from typing import List, Optional

from app.ports.session_store import SessionData


def _sess_key(sid: str) -> str:
    return f"sess:{sid}"


def _user_key(user_id: uuid.UUID) -> str:
    return f"usess:{user_id}"


def _dump(data: SessionData) -> str:
    return json.dumps({
        "user_id": str(data.user_id),
        "active_org_id": None if data.active_org_id is None else str(data.active_org_id),
        "active_company_id": (None if data.active_company_id is None
                              else str(data.active_company_id)),
    })


def _load(sid: str, raw: str) -> SessionData:
    d = json.loads(raw)
    return SessionData(
        session_id=sid,
        user_id=uuid.UUID(d["user_id"]),
        active_org_id=uuid.UUID(d["active_org_id"]) if d.get("active_org_id") else None,
        active_company_id=(uuid.UUID(d["active_company_id"])
                           if d.get("active_company_id") else None),
    )


class RedisSessionStore:
    """``SessionStore`` backed by Redis."""

    def __init__(self, client, ttl_seconds: int) -> None:
        self._r = client
        self._ttl = ttl_seconds

    def create(self, *, user_id: uuid.UUID,
               active_org_id: Optional[uuid.UUID] = None,
               active_company_id: Optional[uuid.UUID] = None) -> SessionData:
        sid = secrets.token_urlsafe(32)
        data = SessionData(session_id=sid, user_id=user_id,
                           active_org_id=active_org_id,
                           active_company_id=active_company_id)
        self._r.setex(_sess_key(sid), self._ttl, _dump(data))
        self._r.sadd(_user_key(user_id), sid)
        self._r.expire(_user_key(user_id), self._ttl)
        return data

    def get(self, session_id: str) -> Optional[SessionData]:
        raw = self._r.get(_sess_key(session_id))
        if raw is None:
            return None
        self._r.expire(_sess_key(session_id), self._ttl)   # sliding TTL
        return _load(session_id, raw)

    def set_active(self, session_id: str, *,
                   active_org_id: Optional[uuid.UUID] = None,
                   active_company_id: Optional[uuid.UUID] = None) -> Optional[SessionData]:
        current = self.get(session_id)
        if current is None:
            return None
        updated = SessionData(
            session_id=session_id, user_id=current.user_id,
            active_org_id=active_org_id, active_company_id=active_company_id)
        self._r.setex(_sess_key(session_id), self._ttl, _dump(updated))
        self._r.sadd(_user_key(current.user_id), session_id)
        self._r.expire(_user_key(current.user_id), self._ttl)
        return updated

    def destroy(self, session_id: str) -> None:
        raw = self._r.get(_sess_key(session_id))
        if raw is not None:
            user_id = json.loads(raw)["user_id"]
            self._r.srem(f"usess:{user_id}", session_id)
        self._r.delete(_sess_key(session_id))

    def destroy_all_for_user(self, user_id: uuid.UUID) -> int:
        sids = self._r.smembers(_user_key(user_id))
        count = 0
        for sid in sids:
            if self._r.delete(_sess_key(sid)):
                count += 1
        self._r.delete(_user_key(user_id))
        return count

    def list_for_user(self, user_id: uuid.UUID) -> List[str]:
        # Prune ids whose session blob has expired, so the set stays truthful.
        live: List[str] = []
        for sid in self._r.smembers(_user_key(user_id)):
            if self._r.exists(_sess_key(sid)):
                live.append(sid)
            else:
                self._r.srem(_user_key(user_id), sid)
        return live
