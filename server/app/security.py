"""Signed cookies for the session id and the in-flight OAuth transaction (B2.4).

The browser only ever holds **signed, opaque** values (ADR-0015): the session
cookie carries the Redis session id (never user data), and a short-lived OAuth
cookie carries the ``state`` + PKCE ``code_verifier`` between ``/auth/login`` and
``/auth/callback``. Both are signed with ``SESSION_SECRET`` (itsdangerous), so a
tampered or forged cookie is rejected.

Attributes (12-factor via settings, P2): ``httpOnly`` always (JS can't read the
id), ``Secure`` in prod (HTTPS), ``SameSite=Lax`` so the cookie survives the
top-level redirect back from Google but isn't sent on cross-site subrequests.
CORS already allows credentials (``main.py``), so the client dev origin can send
the cookie cross-origin.
"""
from __future__ import annotations

from typing import Optional

from fastapi import Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .settings import Settings

_OAUTH_COOKIE = "lf_oauth"
_OAUTH_MAX_AGE = 600          # 10 minutes to complete the Google round-trip


def _session_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt="lf-session")


def _oauth_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt="lf-oauth")


def _cookie_kwargs(settings: Settings) -> dict:
    kw = dict(httponly=True, secure=settings.session_cookie_secure,
              samesite=settings.session_cookie_samesite, path="/")
    if settings.session_cookie_domain:
        kw["domain"] = settings.session_cookie_domain
    return kw


# --- session cookie ---------------------------------------------------------
def set_session_cookie(response: Response, settings: Settings,
                       session_id: str) -> None:
    value = _session_serializer(settings).dumps(session_id)
    response.set_cookie(settings.session_cookie_name, value,
                        max_age=settings.session_ttl, **_cookie_kwargs(settings))


def read_session_cookie(request: Request, settings: Settings) -> Optional[str]:
    raw = request.cookies.get(settings.session_cookie_name)
    if not raw:
        return None
    try:
        return _session_serializer(settings).loads(raw, max_age=settings.session_ttl)
    except BadSignature:
        return None


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie_name, path="/",
                          domain=settings.session_cookie_domain or None)


# --- OAuth transaction cookie (state + PKCE verifier) -----------------------
def set_oauth_cookie(response: Response, settings: Settings,
                     *, state: str, code_verifier: str) -> None:
    value = _oauth_serializer(settings).dumps(
        {"state": state, "code_verifier": code_verifier})
    response.set_cookie(_OAUTH_COOKIE, value, max_age=_OAUTH_MAX_AGE,
                        **_cookie_kwargs(settings))


def has_oauth_cookie(request: Request) -> bool:
    """Whether the browser sent the OAuth cookie at all (for failure logging)."""
    return _OAUTH_COOKIE in request.cookies


def read_oauth_cookie(request: Request, settings: Settings) -> Optional[dict]:
    raw = request.cookies.get(_OAUTH_COOKIE)
    if not raw:
        return None
    try:
        return _oauth_serializer(settings).loads(raw, max_age=_OAUTH_MAX_AGE)
    except BadSignature:
        return None


def clear_oauth_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(_OAUTH_COOKIE, path="/",
                          domain=settings.session_cookie_domain or None)
