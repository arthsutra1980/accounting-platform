"""Plan 0022 BE1 — the signed link to a local original (AC2, fixtures F-A, F-B,
F-C, F-F). No database."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid

import pytest

from app.adapters.storage.signed_links import (LinkClaims, LinkExpired,
                                               LinkInvalid, link_key,
                                               make_token, read_token)

ORG = uuid.UUID("11111111-1111-1111-1111-111111111111")
COMPANY = uuid.UUID("22222222-2222-2222-2222-222222222222")
REF = f"local:org/{ORG}/company/{COMPANY}/2026/12/abc.pdf"
NOW = 1797500000
KEY = link_key("s", "")


def _token(key=KEY, expires_at=NOW + 300):
    return make_token(key, ref=REF, org_id=ORG, company_id=COMPANY,
                      content_type="application/pdf", filename='Inv "A".pdf',
                      expires_at=expires_at)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _signed(payload: bytes) -> str:
    return f"{_b64(payload)}.{_b64(hmac.new(KEY, payload, hashlib.sha256).digest())}"


def _payload(**changes) -> bytes:
    data = {"v": 1, "r": REF, "o": str(ORG), "c": str(COMPANY),
            "t": "application/pdf", "n": "a.pdf", "e": NOW + 300}
    data.update(changes)
    return json.dumps(data).encode()


def test_round_trip():                                                  # F-A
    token = _token()
    assert read_token(KEY, token, now=NOW + 10) == LinkClaims(
        REF, ORG, COMPANY, "application/pdf", 'Inv "A".pdf', NOW + 300)
    payload, _sig = token.split(".")
    raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    assert list(json.loads(raw)) == ["v", "r", "o", "c", "t", "n", "e"]
    assert b": " not in raw and "=" not in token


def test_one_changed_payload_character_is_invalid():                    # F-B
    token = _token()
    changed = token[:10] + ("A" if token[10] != "A" else "B") + token[11:]
    with pytest.raises(LinkInvalid):
        read_token(KEY, changed, now=NOW)


def test_expiry():                                                      # F-C
    token = _token()
    assert read_token(KEY, token, now=NOW + 299.9)
    for now in (NOW + 300, NOW + 301):
        with pytest.raises(LinkExpired):
            read_token(KEY, token, now=now)


def test_a_bad_signature_is_invalid_even_when_expired():
    with pytest.raises(LinkInvalid):
        read_token(b"other", _token(), now=NOW + 10_000)


def test_the_key(monkeypatch):                                          # F-F
    assert KEY == hmac.new(b"s", b"ledgerflow/original-links/v1",
                           hashlib.sha256).digest()
    assert link_key("s", "x") == b"x"
    assert read_token(link_key("s", ""), _token(), now=NOW)
    with pytest.raises(LinkInvalid):
        read_token(link_key("s", "x"), _token(), now=NOW)


@pytest.mark.parametrize("token", [
    "", ".", "abc", "a.b.c", _token() + ".x", "!!!!.!!!!", "a.a",
    _token() + "=", _token().replace(".", "=."), "é.é",
    _signed(b"not json"), _signed(b"\xff"), _signed(b"[1]"), _signed(b"{}"),
    _signed(_payload(v=2)), _signed(_payload(e="soon")),
    _signed(_payload(e=True)), _signed(_payload(o="nope")),
    _signed(_payload(r=5)),
])
def test_malformed_tokens_are_invalid(token):
    with pytest.raises(LinkInvalid):
        read_token(KEY, token, now=NOW)
