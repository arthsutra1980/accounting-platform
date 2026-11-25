"""Port: the external identity provider (ADR-0015).

Google is the only provider today (Authorization Code + PKCE, backend-mediated),
but the server keeps its own users/roles/tenancy — the provider only *attests*
an identity (Google ``sub`` + verified email). Keeping it behind a port means a
second OIDC provider or email-password could be added later without touching the
auth endpoints (the identity model is already provider-agnostic — ADR-0015).

Adapter: ``app.adapters.auth.google_oauth.GoogleOAuthProvider`` (P3).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class LoginChallenge:
    """What ``start_login`` returns: the URL to redirect the browser to, plus the
    ``state`` and PKCE ``code_verifier`` the callback must present back (the
    endpoint stashes these in a signed, short-lived cookie — B2.4)."""

    authorization_url: str
    state: str
    code_verifier: str


@dataclass(frozen=True)
class ExternalIdentity:
    """A verified identity attested by the provider."""

    google_sub: str
    email: str
    name: str
    email_verified: bool


class IdentityProvider(Protocol):
    def start_login(self) -> LoginChallenge:
        """Begin a login: build the authorization URL with a fresh state + PKCE."""
        ...

    def exchange_code(self, *, code: str, code_verifier: str) -> ExternalIdentity:
        """Exchange an authorization code (with the PKCE verifier) for the
        verified identity. Raises on an invalid/failed exchange."""
        ...
