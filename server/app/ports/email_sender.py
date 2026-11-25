"""Port: transactional email (ADR-0018).

A real seam (P3): invites/reminders go out through here. Two adapters are built
now and selected by ``EMAIL_PROVIDER`` env (``log`` | ``resend``) in ``deps.py``,
so dev↔prod is a config switch — ``LogEmailSender`` (logs, sends nothing) for
dev/test, ``ResendEmailSender`` for prod. Not tied to any cloud vendor.
"""
from __future__ import annotations

from typing import Optional, Protocol


class EmailSender(Protocol):
    def send(self, *, to: str, subject: str, text: str,
             html: Optional[str] = None) -> None:
        """Send one email. Raises on a hard send failure (prod adapter)."""
        ...
