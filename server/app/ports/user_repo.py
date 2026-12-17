"""Port: the global user directory (identity plane, ADR-0017).

One row per person (Google ``sub`` + verified email). An invited user exists
with ``google_sub=None`` / ``status='invited'`` until first sign-in binds the
Google identity. No SQLAlchemy here — the adapter lives in
``app.adapters.persistence`` (P3).
"""
from __future__ import annotations

from typing import Optional, Protocol
import uuid

from .dto import User


class UserRepo(Protocol):
    def get(self, user_id: uuid.UUID) -> Optional[User]: ...

    def get_many(self, user_ids) -> "dict[uuid.UUID, User]":
        """The users among ``user_ids`` (one query)."""
        ...

    def get_by_google_sub(self, google_sub: str) -> Optional[User]: ...

    def get_by_email(self, email: str) -> Optional[User]:
        """Match is case-insensitive (email stored lowercased)."""
        ...

    def create(self, *, email: str, google_sub: Optional[str] = None,
               name: Optional[str] = None, status: str = "active") -> User: ...

    def bind_google(self, user_id: uuid.UUID, *, google_sub: str,
                    name: Optional[str] = None) -> User:
        """Bind a Google identity to an invited user and mark it active. A
        suspended or disabled user keeps that status."""
        ...

    def set_status(self, user_id: uuid.UUID, status: str) -> User: ...

    def suspend(self, user_id: uuid.UUID, *, by: Optional[uuid.UUID],
                reason: str) -> User:
        """Status ``suspended`` plus when / who / why (plan 0023 AC3)."""
        ...

    def reactivate(self, user_id: uuid.UUID, *, status: str) -> User:
        """Set ``status`` and clear the three suspension fields."""
        ...

    def set_platform_admin(self, user_id: uuid.UUID, value: bool) -> User: ...

    def list_platform_admins(self, *, for_update: bool = False) -> list[User]:
        """By email. ``for_update`` locks the rows (the last-admin guard)."""
        ...
