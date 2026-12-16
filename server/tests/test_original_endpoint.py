"""Plan 0021 BE2 — ``GET /documents/{id}/original`` (AC1) and the ``original``
block on the document detail (AC2). Needs the test Postgres. R2 is a real
boto3 client with fake credentials: signing is offline, so the URL's query is
the real thing."""
from __future__ import annotations

import datetime as dt
import uuid
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from sqlalchemy import select

from app import deps
from app.adapters.persistence import models as m
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.adapters.storage.r2 import R2BlobStorage, make_r2_client
from app.ports.blob_storage import (BlobAccessDenied, BlobNotSupported,
                                    BlobStorageError)
from test_invoice_dedupe import _send, _setup

DOCS = "/api/v1/documents"


def _r2():
    return R2BlobStorage(make_r2_client(
        endpoint="https://acct.r2.example.com", access_key_id="AK",
        secret_access_key="SK"), "originals")


def _edit(engine, org, company, document_id, **fields):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        row = s.scalars(select(m.Document).where(
            m.Document.id == uuid.UUID(document_id))).one()
        for k, v in fields.items():
            setattr(row, k, v)


def _as_r2(engine, org, company, doc):
    """Re-point the document's stored ref at the r2 scheme (same key)."""
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        row = s.scalars(select(m.Document).where(
            m.Document.id == uuid.UUID(doc["id"]))).one()
        ref = "r2:" + row.storage_ref.split(":", 1)[1]
        row.storage_ref = ref
        return ref


class _Raises:
    def __init__(self, exc):
        self.exc = exc

    def presigned_get_url(self, *a, **k):
        raise self.exc


def _use_blobs(client, blobs):
    client.app.dependency_overrides[deps.get_blob_storage] = lambda: blobs


def test_r2_answer_is_a_five_minute_inline_url(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, 'inv "q"\r\n\\é.pdf')
    ref = _as_r2(engine, org, a, doc)
    _use_blobs(client, _r2())

    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["expires_in"] == 300
    assert body["content_type"] == "application/pdf"
    stored = client.get(f"{DOCS}/{doc['id']}").json()["filename"]
    assert body["filename"] == stored
    assert body["byte_size"] and body["byte_size"] > 0
    url = urlparse(body["url"])
    assert url.path == f"/originals/{ref[3:]}"
    q = parse_qs(url.query)
    assert q["X-Amz-Expires"] == ["300"]
    assert q["response-content-type"] == ["application/pdf"]
    disp = q["response-content-disposition"][0]
    # backslash stripped, non-ASCII replaced in the ASCII form
    assert disp.startswith('inline; filename="inv %22q%22%0D%0A_.pdf"; '
                           "filename*=UTF-8''")
    assert unquote(disp.split("UTF-8''")[1]) == stored


def test_local_disk_answers_with_a_signed_link_to_the_api(client):     # F-G
    _setup(client)
    doc = _send(client, "a.pdf")
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["url"].startswith("/api/v1/originals/")
    assert body["expires_in"] == 300
    assert body["content_type"] == "application/pdf"
    assert body["byte_size"] > 0


def test_an_r2_ref_on_local_disk_is_not_available_here(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    _as_r2(engine, org, a, doc)
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 404
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["detail"] == {
        "code": "not_available_here",
        "message": "Original isn't available in this environment."}


def test_a_row_without_an_original_is_404_no_original(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    _edit(engine, org, a, doc["id"], storage_ref=None)
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 404
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["detail"] == {
        "code": "no_original",
        "message": "No original was kept for this document. It was uploaded "
                   "before originals were stored."}


def test_a_deleted_original_is_410_with_the_ist_date(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    # 20:00 UTC on 31 Mar is already 1 Apr in India
    _edit(engine, org, a, doc["id"], storage_ref=None,
          original_deleted_at=dt.datetime(2035, 3, 31, 20, 0,
                                          tzinfo=dt.timezone.utc))
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 410
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["detail"] == {
        "code": "original_deleted",
        "message": "The original was deleted on 1 Apr 2035 under the "
                   "document retention policy.",
        "deleted_on": "2035-04-01"}


def test_storage_errors_are_503(client, caplog):
    import logging
    logging.getLogger("app.api.documents").disabled = False  # alembic disables
    caplog.set_level(logging.WARNING)
    _setup(client)
    doc = _send(client, "a.pdf")
    for exc in (BlobStorageError("boom"), BlobAccessDenied("foreign ref")):
        _use_blobs(client, _Raises(exc))
        r = client.get(f"{DOCS}/{doc['id']}/original")
        assert r.status_code == 503
        assert r.headers["cache-control"] == "no-store"
        assert r.json()["detail"] == {
            "code": "storage_unavailable",
            "message": "The original can't be opened right now. Try again in "
                       "a minute."}
    assert any(rec.levelname == "ERROR" and "foreign ref" in rec.getMessage()
               for rec in caplog.records)


def test_not_supported_maps_even_when_the_backend_raises_it(client):
    _setup(client)
    doc = _send(client, "a.pdf")
    _use_blobs(client, _Raises(BlobNotSupported("no")))
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "not_available_here"


def test_another_companys_document_is_404_string(client):
    _org, _a, b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    client.post("/api/v1/session/active-company", json={"company_id": b})
    r = client.get(f"{DOCS}/{doc['id']}/original")
    assert r.status_code == 404
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["detail"] == "Document not found"
    assert client.get(f"{DOCS}/{uuid.uuid4()}/original").status_code == 404


def test_discarded_documents_answer_the_same(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    _as_r2(engine, org, a, doc)
    _use_blobs(client, _r2())
    assert client.delete(f"{DOCS}/{doc['id']}").status_code == 204
    assert client.get(f"{DOCS}/{doc['id']}/original").status_code == 200


# --- AC2 ------------------------------------------------------------------
def test_detail_carries_the_original_block(client, engine):
    org, a, _b, _r = _setup(client)
    doc = _send(client, "a.pdf")
    got = client.get(f"{DOCS}/{doc['id']}").json()["original"]
    assert got["state"] == "stored"
    assert got["content_type"] == "application/pdf"
    assert got["byte_size"] > 0
    assert (got["retention_class"], got["retain_until"],
            got["deleted_at"]) == (None, None, None)

    _edit(engine, org, a, doc["id"], retention_class="books",
          retain_until=dt.date(2035, 3, 31))
    got = client.get(f"{DOCS}/{doc['id']}").json()["original"]
    assert (got["retention_class"], got["retain_until"]) == (
        "books", "2035-03-31")

    _edit(engine, org, a, doc["id"], storage_ref=None,
          original_deleted_at=dt.datetime(2035, 3, 31, 20, 44, 9,
                                          tzinfo=dt.timezone.utc))
    got = client.get(f"{DOCS}/{doc['id']}").json()["original"]
    assert got["state"] == "deleted"
    assert got["deleted_at"] == "2035-04-01T02:14:09+05:30"

    _edit(engine, org, a, doc["id"], original_deleted_at=None,
          retention_class=None, retain_until=None)
    got = client.get(f"{DOCS}/{doc['id']}").json()["original"]
    assert got == {"state": "none", "content_type": None, "byte_size": None,
                   "retention_class": None, "retain_until": None,
                   "deleted_at": None}


def test_the_list_payload_is_unchanged(client):
    _setup(client)
    _send(client, "a.pdf")
    [row] = client.get(DOCS).json()["documents"]
    assert "original" not in row


def test_the_extraction_save_returns_the_block_too(client):
    _setup(client)
    doc = _send(client, "a.pdf")
    detail = client.get(f"{DOCS}/{doc['id']}").json()
    r = client.put(f"{DOCS}/{doc['id']}/extraction",
                   json={"invoices": detail["extraction"]["invoices"]})
    assert r.status_code == 200, r.text
    assert r.json()["original"]["state"] == "stored"
