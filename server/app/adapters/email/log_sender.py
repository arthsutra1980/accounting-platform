"""Dev/test EmailSender: logs the message and sends nothing (ADR-0018).

So onboarding works end-to-end with no email provider configured — the invite
link is printed to stdout (12-factor logs, P2) for a developer to copy.
"""
from __future__ import annotations

import logging
from typing import Optional

_log = logging.getLogger("ledgerflow.email")


class LogEmailSender:
    def __init__(self, sender: str = "LedgerFlow <onboarding@localhost>") -> None:
        self._sender = sender

    def send(self, *, to: str, subject: str, text: str,
             html: Optional[str] = None) -> None:
        _log.info("EMAIL (dev, not sent)\n  from: %s\n  to: %s\n  subject: %s\n%s",
                  self._sender, to, subject, text)
