"""Unit tests for GoogleOAuthProvider (B2.2): PKCE build + mocked token exchange."""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.adapters.auth.google_oauth import GoogleOAuthProvider
from app.ports.identity_provider import ExternalIdentity


def _b64url(obj: dict) -> str:
    raw = json.dumps(obj).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _fake_id_token(claims: dict) -> str:
    return f"{_b64url({'alg': 'RS256'})}.{_b64url(claims)}.sig"


def _provider(handler) -> GoogleOAuthProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GoogleOAuthProvider(
        client_id="cid", client_secret="secret",
        redirect_uri="http://localhost:8000/api/v1/auth/callback",
        http_client=client)


def test_start_login_builds_pkce_authorization_url():
    p = _provider(lambda req: httpx.Response(200, json={}))
    ch = p.start_login()
    q = parse_qs(urlparse(ch.authorization_url).query)
    assert q["client_id"] == ["cid"]
    assert q["response_type"] == ["code"]
    assert q["code_challenge_method"] == ["S256"]
    assert q["state"] == [ch.state]
    # the challenge must be S256(verifier) — PKCE correctness
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(ch.code_verifier.encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == [expected]


def test_exchange_code_returns_identity():
    captured = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = req.content.decode()
        token = _fake_id_token({"sub": "google-abc", "email": "User@Gmail.com",
                                "email_verified": True, "name": "A User"})
        return httpx.Response(200, json={"id_token": token,
                                         "access_token": "at"})

    p = _provider(handler)
    ident = p.exchange_code(code="authcode", code_verifier="verifier-123")
    assert isinstance(ident, ExternalIdentity)
    assert ident.google_sub == "google-abc"
    assert ident.email == "user@gmail.com"      # normalised lowercase
    assert ident.name == "A User"
    # the PKCE verifier + code were sent to the token endpoint
    assert "code_verifier=verifier-123" in captured["body"]
    assert "grant_type=authorization_code" in captured["body"]


def test_exchange_code_rejects_unverified_email():
    def handler(req):
        token = _fake_id_token({"sub": "s", "email": "x@y.com",
                                "email_verified": False})
        return httpx.Response(200, json={"id_token": token})

    with pytest.raises(ValueError, match="not verified"):
        _provider(handler).exchange_code(code="c", code_verifier="v")


def test_exchange_code_raises_on_token_error():
    p = _provider(lambda req: httpx.Response(400, text="bad_request"))
    with pytest.raises(ValueError, match="token exchange failed"):
        p.exchange_code(code="c", code_verifier="v")
