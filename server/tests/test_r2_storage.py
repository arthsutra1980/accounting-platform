"""Plan 0007 A.2 — the R2 BlobStorage adapter against an in-memory fake S3.
No R2, no network, no database."""
from __future__ import annotations

import datetime as dt
import io
import uuid

import pytest
from botocore.exceptions import ClientError

from app.adapters.storage.r2 import R2BlobStorage
from app.ports.blob_storage import (BlobAccessDenied, BlobNotFound,
                                    BlobNotSupported, BlobStorageError)
from app.services.document_storage import storage_key


def _error(code, operation):
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class _FakeS3:
    """The five S3 calls the adapter makes, with S3's error codes."""

    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, ContentType, IfNoneMatch):
        if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
            raise _error("PreconditionFailed", "PutObject")
        self.objects[Bucket, Key] = (Body, ContentType)

    def get_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _error("NoSuchKey", "GetObject")
        return {"Body": io.BytesIO(self.objects[Bucket, Key][0])}

    def head_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _error("404", "HeadObject")
        return {}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        return (f"https://fake.r2/{Params['Bucket']}/{Params['Key']}"
                f"?op={operation}&expires={ExpiresIn}")


def test_r2_round_trip():
    org, company, doc = (uuid.uuid4() for _ in range(3))
    tenant = dict(org_id=org, company_id=company)
    s3 = _FakeS3()
    store = R2BlobStorage(s3, "originals")
    key = storage_key(org, company, doc, "pdf", on=dt.date(2026, 4, 10))

    ref = store.put(key, b"original bytes", "application/pdf")
    assert ref == f"r2:{key}"
    assert s3.objects["originals", key][1] == "application/pdf"
    with pytest.raises(BlobStorageError):               # never overwrites
        store.put(key, b"second", "application/pdf")
    assert store.exists(ref, **tenant)
    assert store.get(ref, **tenant) == b"original bytes"
    assert store.presigned_get_url(ref, 300, **tenant) == (
        f"https://fake.r2/originals/{key}?op=get_object&expires=300")

    other = dict(org_id=org, company_id=uuid.uuid4())   # tenant wall
    for call in (store.get, store.exists, store.delete):
        with pytest.raises(BlobAccessDenied):
            call(ref, **other)
    with pytest.raises(BlobAccessDenied):
        store.presigned_get_url(ref, 300, **other)

    local_ref = f"local:{key}"            # plan 0021 F1: another backend's
    for call in (store.get, store.exists, store.delete):     # ref is real
        with pytest.raises(BlobNotSupported):                # data, not a
            call(local_ref, **tenant)                        # bad ref
    with pytest.raises(BlobNotSupported):
        store.presigned_get_url(local_ref, 300, **tenant)
    with pytest.raises(BlobAccessDenied):
        store.get(f"s3:{key}", **tenant)

    store.delete(ref, **tenant)
    assert not store.exists(ref, **tenant)
    with pytest.raises(BlobNotFound):
        store.get(ref, **tenant)


def test_presigned_url_signs_the_response_headers(tmp_path):
    """Plan 0021 AC1: ``download_name`` / ``content_type`` reach the signed
    ``get_object`` Params (checked against a fake S3, then against the real
    botocore signer)."""
    org, company, doc = (uuid.uuid4() for _ in range(3))
    tenant = dict(org_id=org, company_id=company)
    key = storage_key(org, company, doc, "pdf", on=dt.date(2026, 4, 10))
    seen = {}

    class _Spy(_FakeS3):
        def generate_presigned_url(self, operation, *, Params, ExpiresIn):
            seen.update(Params)
            return super().generate_presigned_url(
                operation, Params=Params, ExpiresIn=ExpiresIn)

    store = R2BlobStorage(_Spy(), "originals")
    ref = f"r2:{key}"
    store.presigned_get_url(ref, 300, **tenant)
    assert set(seen) == {"Bucket", "Key"}            # nothing extra by default
    store.presigned_get_url(ref, 300, **tenant, download_name="a b.pdf",
                            content_type="application/pdf")
    assert seen["ResponseContentType"] == "application/pdf"
    assert seen["ResponseContentDisposition"] == (
        "inline; filename=\"a b.pdf\"; filename*=UTF-8''a%20b.pdf")

    from app.adapters.storage.r2 import make_r2_client
    real = R2BlobStorage(make_r2_client(
        endpoint="https://acct.r2.example.com", access_key_id="AK",
        secret_access_key="SK"), "originals")
    url = real.presigned_get_url(ref, 300, **tenant, download_name="x.pdf",
                                 content_type="application/pdf")
    assert "response-content-disposition=" in url
    assert "response-content-type=application%2Fpdf" in url


def test_content_disposition_strips_what_could_break_the_header():
    from app.adapters.storage.r2 import content_disposition
    out = content_disposition('a"b\\c\r\nd é.pdf')
    assert out == ("inline; filename=\"abcd _.pdf\"; "
                   "filename*=UTF-8''a%22b%5Ccd%20%C3%A9.pdf")
    assert "\r" not in out and "\n" not in out
    assert content_disposition("").startswith('inline; filename="original"')
