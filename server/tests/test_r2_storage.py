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
                                    BlobStorageError)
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

    store.delete(ref, **tenant)
    assert not store.exists(ref, **tenant)
    with pytest.raises(BlobNotFound):
        store.get(ref, **tenant)
