"""Signed, short-lived tokens naming one stored original (plan 0022, ADR-0045).

The local-disk adapter has no server of its own that honours expiring URLs, so
it issues these and ``GET /api/v1/originals/{token}`` checks them. A token is a
bearer credential, like an R2 presigned URL:

    base64url(compact JSON {v,r,o,c,t,n,e}) "." base64url(HMAC-SHA256)

(both without padding). The signature covers the payload bytes exactly as sent.
The payload is signed, not encrypted: whoever holds a link can read its claims.

Standard library only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass

VERSION = 1
_DERIVE_LABEL = b"ledgerflow/original-links/v1"
_NOTICE_LABEL = b"ledgerflow/suspension-notice/v1"
_NOTICE_KINDS = ("user", "org")
_B64URL = re.compile(r"[A-Za-z0-9_-]+")


class LinkInvalid(Exception):
    """The token is malformed, of another version, or not signed by our key."""


class LinkExpired(Exception):
    """The token is genuine but its time is up."""


@dataclass(frozen=True)
class LinkClaims:
    ref: str
    org_id: uuid.UUID
    company_id: uuid.UUID
    content_type: str
    filename: str
    expires_at: int                                     # unix seconds


def link_key(session_secret: str, blob_url_secret: str) -> bytes:
    """``blob_url_secret`` if set, else a key derived from ``session_secret``
    (so it is never the session-signing secret itself)."""
    if blob_url_secret:
        return blob_url_secret.encode()
    return hmac.new(session_secret.encode(), _DERIVE_LABEL,
                    hashlib.sha256).digest()


def _sign(key: bytes, payload: bytes) -> bytes:
    return hmac.new(key, payload, hashlib.sha256).digest()


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(text: str) -> bytes:
    """Strict: the standard decoder silently skips foreign characters and
    ignores spare trailing bits, so only the canonical spelling is accepted."""
    if not _B64URL.fullmatch(text) or len(text) % 4 == 1:
        raise LinkInvalid("not base64url")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _encode(data) != text:
        raise LinkInvalid("not base64url")
    return data


def make_token(key: bytes, *, ref: str, org_id: uuid.UUID,
               company_id: uuid.UUID, content_type: str, filename: str,
               expires_at: int) -> str:
    payload = json.dumps(
        {"v": VERSION, "r": ref, "o": str(org_id), "c": str(company_id),
         "t": content_type, "n": filename, "e": expires_at},
        separators=(",", ":")).encode()
    return f"{_encode(payload)}.{_encode(_sign(key, payload))}"


def read_token(key: bytes, token: str, *, now: float) -> LinkClaims:
    """The claims of a genuine, unexpired token. The signature is checked
    before anything in the payload is read."""
    parts = token.split(".")
    if len(parts) != 2:
        raise LinkInvalid("not a two-part token")
    payload, signature = _decode(parts[0]), _decode(parts[1])
    if not hmac.compare_digest(signature, _sign(key, payload)):
        raise LinkInvalid("bad signature")
    try:
        data = json.loads(payload)
        if data["v"] != VERSION:
            raise LinkInvalid("unknown version")
        texts = [data[name] for name in ("r", "o", "c", "t", "n")]
        if (not all(isinstance(v, str) for v in texts)
                or type(data["e"]) is not int):
            raise LinkInvalid("wrong claim type")
        ref, org, company, content_type, filename = texts
        claims = LinkClaims(ref, uuid.UUID(org), uuid.UUID(company),
                            content_type, filename, data["e"])
    except (ValueError, KeyError, TypeError) as exc:
        raise LinkInvalid("bad payload") from exc
    if claims.expires_at <= now:
        raise LinkExpired("link has expired")
    return claims


# --- suspension notices (plan 0023 AC2) --------------------------------------
# Same format and signer, another purpose: the key is derived from the link key,
# so neither kind of token is ever accepted as the other.
def _notice_key(key: bytes) -> bytes:
    return hmac.new(key, _NOTICE_LABEL, hashlib.sha256).digest()


def make_notice_token(key: bytes, *, kind: str, target_id: uuid.UUID,
                      expires_at: int) -> str:
    """``key`` is the link key (``link_key``)."""
    payload = json.dumps(
        {"v": VERSION, "k": kind, "id": str(target_id), "e": expires_at},
        separators=(",", ":")).encode()
    return f"{_encode(payload)}.{_encode(_sign(_notice_key(key), payload))}"


def read_notice_token(key: bytes, token: str, *,
                      now: float) -> tuple[str, uuid.UUID]:
    """(kind, target id) of a genuine, unexpired notice token."""
    parts = token.split(".")
    if len(parts) != 2:
        raise LinkInvalid("not a two-part token")
    payload, signature = _decode(parts[0]), _decode(parts[1])
    if not hmac.compare_digest(signature, _sign(_notice_key(key), payload)):
        raise LinkInvalid("bad signature")
    try:
        data = json.loads(payload)
        kind, expires_at = data["k"], data["e"]
        if (data["v"] != VERSION or kind not in _NOTICE_KINDS
                or type(expires_at) is not int):
            raise LinkInvalid("wrong claims")
        target_id = uuid.UUID(data["id"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LinkInvalid("bad payload") from exc
    if expires_at <= now:
        raise LinkExpired("notice has expired")
    return kind, target_id
