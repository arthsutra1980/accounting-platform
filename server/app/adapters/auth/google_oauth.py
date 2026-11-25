"""Google OAuth 2.0 adapter for the ``IdentityProvider`` port (ADR-0015).

Authorization Code + PKCE, backend-mediated:
  1. ``start_login`` builds the Google consent URL with a fresh ``state`` and a
     PKCE pair (S256). The endpoint stores ``state`` + ``code_verifier`` in a
     signed cookie and validates ``state`` on return (CSRF defence).
  2. ``exchange_code`` POSTs the code + ``code_verifier`` to Google's token
     endpoint (server-to-server over TLS) and reads the identity from the
     returned ``id_token``.

On id_token verification: the token is fetched directly from Google's token
endpoint over TLS in this same call, so its integrity is guaranteed by that
channel — per Google's docs, signature re-verification may be skipped when the
id_token is received directly from the token endpoint. We therefore decode the
claims and enforce ``email_verified``; the HTTP client is injected so tests can
mock the token endpoint (and a JWKS check could be slotted in behind this port
later without touching callers).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import Optional
from urllib.parse import urlencode

import httpx

from app.ports.identity_provider import (ExternalIdentity, IdentityProvider,
                                         LoginChallenge)

_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_SCOPES = "openid email profile"


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge) using S256."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class GoogleOAuthProvider(IdentityProvider):
    def __init__(self, *, client_id: str, client_secret: str,
                 redirect_uri: str,
                 http_client: Optional[httpx.Client] = None,
                 auth_endpoint: str = _AUTH_ENDPOINT,
                 token_endpoint: str = _TOKEN_ENDPOINT) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http_client
        self._auth_endpoint = auth_endpoint
        self._token_endpoint = token_endpoint

    def start_login(self) -> LoginChallenge:
        state = secrets.token_urlsafe(32)
        verifier, challenge = _pkce_pair()
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": _SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
        return LoginChallenge(
            authorization_url=f"{self._auth_endpoint}?{urlencode(params)}",
            state=state, code_verifier=verifier)

    def exchange_code(self, *, code: str, code_verifier: str) -> ExternalIdentity:
        data = {
            "code": code,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "redirect_uri": self._redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
        client = self._http or httpx.Client(timeout=10.0)
        try:
            resp = client.post(self._token_endpoint, data=data)
        finally:
            if self._http is None:
                client.close()
        if resp.status_code != 200:
            raise ValueError(
                f"token exchange failed ({resp.status_code}): {resp.text[:200]}")
        payload = resp.json()
        id_token = payload.get("id_token")
        if not id_token:
            raise ValueError("token response had no id_token")
        claims = self._decode_id_token(id_token)
        email = (claims.get("email") or "").strip().lower()
        sub = claims.get("sub")
        if not sub or not email:
            raise ValueError("id_token missing sub/email")
        email_verified = bool(claims.get("email_verified", False))
        if not email_verified:
            raise ValueError(f"Google email {email} is not verified")
        return ExternalIdentity(
            google_sub=str(sub), email=email,
            name=claims.get("name") or "", email_verified=email_verified)

    @staticmethod
    def _decode_id_token(id_token: str) -> dict:
        parts = id_token.split(".")
        if len(parts) != 3:
            raise ValueError("malformed id_token")
        return json.loads(_b64url_decode(parts[1]))
