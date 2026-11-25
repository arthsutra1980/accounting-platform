"""Prod EmailSender: Resend API (ADR-0018).

Posts to the Resend REST API over HTTPS. The HTTP client is injected so the
adapter is unit-testable with a mocked endpoint; in prod it builds its own
client. Needs ``RESEND_API_KEY`` and a verified sender domain (``EMAIL_FROM``).
"""
from __future__ import annotations

from typing import Optional

import httpx

_RESEND_ENDPOINT = "https://api.resend.com/emails"


class ResendEmailSender:
    def __init__(self, *, api_key: str, sender: str,
                 http_client: Optional[httpx.Client] = None,
                 endpoint: str = _RESEND_ENDPOINT) -> None:
        self._api_key = api_key
        self._sender = sender
        self._http = http_client
        self._endpoint = endpoint

    def send(self, *, to: str, subject: str, text: str,
             html: Optional[str] = None) -> None:
        if not self._api_key:
            raise RuntimeError("RESEND_API_KEY is not set")
        body = {"from": self._sender, "to": [to], "subject": subject, "text": text}
        if html:
            body["html"] = html
        client = self._http or httpx.Client(timeout=10.0)
        try:
            resp = client.post(
                self._endpoint, json=body,
                headers={"Authorization": f"Bearer {self._api_key}"})
        finally:
            if self._http is None:
                client.close()
        if resp.status_code >= 300:
            raise RuntimeError(
                f"Resend send failed ({resp.status_code}): {resp.text[:200]}")
