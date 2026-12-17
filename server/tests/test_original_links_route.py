"""Plan 0022 BE3 — ``GET /api/v1/originals/{token}`` (AC2, fixtures F-A..F-F).
The route needs no database; only the end-to-end tests use the test Postgres."""
from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import deps
from app.adapters.storage.local_disk import LocalDiskBlobStorage
from app.adapters.storage.signed_links import link_key, make_token
from app.api import originals
from app.ports.blob_storage import BlobNotSupported, BlobStorageError
from app.settings import Settings
from test_invoice_dedupe import _send, _setup

ORG = uuid.UUID("11111111-1111-1111-1111-111111111111")
COMPANY = uuid.UUID("22222222-2222-2222-2222-222222222222")
TENANT = dict(org_id=ORG, company_id=COMPANY)
KEY_PATH = f"org/{ORG}/company/{COMPANY}/2026/12/abc.pdf"
REF = f"local:{KEY_PATH}"
NAME = 'Inv "A".pdf'
NOW = 1797500000
DATA = b"%PDF-1.4 \x00\xff bytes"


class Env:
    def __init__(self, tmp_path):
        self.now = NOW
        self.settings = Settings(session_secret="s", blob_url_secret="")
        self.store = LocalDiskBlobStorage(
            tmp_path / "store", link_key=link_key("s", ""),
            clock=lambda: self.now)
        assert self.store.put(KEY_PATH, DATA, "application/pdf") == REF
        self.blobs = self.store
        app = FastAPI()
        app.include_router(originals.router)
        app.dependency_overrides[deps.get_settings] = lambda: self.settings
        app.dependency_overrides[deps.get_blob_storage] = lambda: self.blobs
        self.client = TestClient(app)

    def link(self):
        return self.store.presigned_get_url(
            REF, 300, download_name=NAME, content_type="application/pdf",
            **TENANT)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    monkeypatch.setattr(originals, "_now", lambda: e.now)
    return e


def _refused(r, status, code, message):
    assert r.status_code == status, r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"detail": {"code": code, "message": message}}


INVALID = (403, "link_invalid", "This link isn't valid.")
MISSING = (404, "original_missing", "The original file is no longer here.")


def test_a_valid_link_streams_the_file(env):                            # F-A
    url = env.link()
    env.now = NOW + 10
    r = env.client.get(url)
    assert r.status_code == 200, r.text
    assert r.content == DATA
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-length"] == str(len(DATA))
    assert r.headers["content-disposition"] == (
        'inline; filename="Inv A.pdf"; '
        "filename*=UTF-8''Inv%20%22A%22.pdf")
    assert r.headers["cache-control"] == "private, max-age=290"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "Origin" in r.headers["vary"]
    assert "content-security-policy" not in r.headers
    assert "set-cookie" not in r.headers


def test_a_tampered_link_is_403(env):                                   # F-B
    url = env.link()
    at = url.rindex("/") + 10
    changed = url[:at] + ("A" if url[at] != "A" else "B") + url[at + 1:]
    _refused(env.client.get(changed), *INVALID)
    _refused(env.client.get("/api/v1/originals/nonsense"), *INVALID)


def test_an_expired_link_is_410(env):                                   # F-C
    url = env.link()
    env.now = NOW + 301
    _refused(env.client.get(url), 410, "link_expired",
             "This link has expired. Open the original again.")


def test_a_deleted_file_is_404(env):                                    # F-D
    url = env.link()
    env.store.delete(REF, **TENANT)
    _refused(env.client.get(url), *MISSING)


def test_the_adapters_tenant_wall_holds_behind_the_signature(env):      # F-E
    token = make_token(
        link_key("s", ""), ref=REF, org_id=ORG, company_id=uuid.uuid4(),
        content_type="application/pdf", filename=NAME, expires_at=NOW + 300)
    _refused(env.client.get(f"/api/v1/originals/{token}"), *INVALID)


def test_setting_blob_url_secret_invalidates_derived_links(env):        # F-F
    url = env.link()
    assert env.client.get(url).status_code == 200
    env.settings = Settings(session_secret="s", blob_url_secret="x")
    _refused(env.client.get(url), *INVALID)


@pytest.mark.parametrize("exc,expected", [
    (BlobNotSupported("switched"), MISSING),
    (BlobStorageError("boom"), (
        503, "storage_unavailable",
        "The original can't be opened right now. Try again in a minute.")),
])
def test_other_storage_failures(env, exc, expected):
    class _Raises:
        def get(self, *a, **k):
            raise exc

    url = env.link()
    env.blobs = _Raises()
    _refused(env.client.get(url), *expected)


# --- end to end, with the real app -------------------------------------------
def _issued_link(client):
    _setup(client)
    doc = _send(client, "a.pdf")
    r = client.get(f"/api/v1/documents/{doc['id']}/original")
    assert r.status_code == 200, r.text
    return r.json()["url"]


def test_a_link_from_the_original_endpoint_needs_no_cookie(client):
    url = _issued_link(client)
    client.cookies.clear()
    assert client.get("/api/v1/documents").status_code == 401
    r = client.get(url)
    assert r.status_code == 200, r.text
    [stored] = [p for p in client.blob_root.rglob("*") if p.is_file()]
    assert r.content == stored.read_bytes()
    assert r.headers["content-type"] == "application/pdf"


def test_a_local_link_after_switching_to_r2_is_404(client):
    class _R2Stub:
        def get(self, *a, **k):
            raise BlobNotSupported("blob ref belongs to the 'local' backend")

    url = _issued_link(client)
    client.app.dependency_overrides[deps.get_blob_storage] = lambda: _R2Stub()
    _refused(client.get(url), *MISSING)


def test_every_answer_varies_on_origin(env):
    """A cached no-Origin (<img>) response must not be reused for a CORS fetch
    (plan 0022 V1 nit): 200s and refusals both say Vary: Origin, and a request
    with an Origin is answered the same way."""
    url = env.link()
    env.now = NOW + 10
    plain = env.client.get(url)
    cors = env.client.get(url, headers={"Origin": "http://localhost:3000"})
    bad = env.client.get(url[:-1] + ("A" if url[-1] != "A" else "B"))
    assert "Origin" in plain.headers["vary"]
    assert "Origin" in cors.headers["vary"]
    assert "Origin" in bad.headers["vary"]

