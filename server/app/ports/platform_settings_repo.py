"""Port: platform-wide settings an admin edits in the panel (plan 0023 AC8).
Identity plane, key → JSON object."""
from __future__ import annotations

import uuid
from typing import Optional, Protocol

from .dto import PlatformSetting


class PlatformSettingsRepo(Protocol):
    def get(self, key: str) -> Optional[PlatformSetting]: ...

    def set(self, key: str, value: dict,
            actor: Optional[uuid.UUID]) -> PlatformSetting:
        """Create or replace ``key``, stamping who and when."""
        ...
