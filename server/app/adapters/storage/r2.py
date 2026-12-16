"""``BlobStorage`` on Cloudflare R2, through its S3-compatible API (ADR-0022).

The bucket is **private**: nothing here sets an ACL, uploads happen server-side
only, and the one way to hand a file out without credentials is a short-lived
presigned GET. Keys follow the same server-built, tenant-scoped scheme as the
other adapters, and every operation on an existing object checks the ref against
the caller's tenant prefix.

The S3 client is injected, so tests need neither boto3's network nor real R2.
"""
from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError

from app.ports.blob_storage import (BlobAccessDenied, BlobNotFound,
                                    BlobStorageError, is_safe_key,
                                    tenant_prefix)

SCHEME = "r2"

# The longest lifetime SigV4 allows for a presigned URL.
MAX_PRESIGN_TTL = 7 * 24 * 60 * 60

_MISSING = frozenset({"NoSuchKey", "NotFound", "404"})


def content_disposition(filename: str) -> str:
    """``inline`` under ``filename`` (plan 0021 AC1): an ASCII-safe
    ``filename="…"`` (quotes, backslashes, control and non-ASCII characters
    replaced) plus the RFC 5987 ``filename*`` carrying the real name."""
    name = filename.replace("\r", "").replace("\n", "")
    ascii_name = "".join(
        "_" if (ord(c) < 32 or ord(c) > 126) else c
        for c in name.replace('"', "").replace("\\", "")).strip() or "original"
    return (f'inline; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(name or 'original', safe='')}")


def make_r2_client(*, endpoint: str, access_key_id: str,
                   secret_access_key: str) -> Any:
    """A boto3 S3 client pointed at R2. Creating it makes no network call."""
    import boto3
    from botocore.config import Config

    return boto3.session.Session().client(
        "s3", endpoint_url=endpoint, region_name="auto",
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=Config(
            signature_version="s3v4",
            # Newer botocore adds checksums by default, which S3-compatible
            # stores do not fully support.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required"))


def _is_missing(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in _MISSING


class R2BlobStorage:
    def __init__(self, client: Any, bucket: str) -> None:
        if not bucket:
            raise ValueError("R2 storage needs a bucket name")
        self._client = client
        self._bucket = bucket

    def _key_for_ref(self, ref: str, org_id: uuid.UUID,
                     company_id: uuid.UUID) -> str:
        scheme, sep, key = ref.partition(":")
        if not sep or scheme != SCHEME:
            raise BlobAccessDenied(f"not a {SCHEME!r} blob ref")
        if not is_safe_key(key):
            raise BlobAccessDenied(f"invalid blob key {key!r}")
        if not key.startswith(tenant_prefix(org_id, company_id)):
            raise BlobAccessDenied("blob ref belongs to another tenant")
        return key

    # --- port ---------------------------------------------------------------
    def put(self, key: str, data: bytes, content_type: str) -> str:
        if not is_safe_key(key):
            raise BlobAccessDenied(f"invalid blob key {key!r}")
        try:
            self._client.put_object(
                Bucket=self._bucket, Key=key, Body=data,
                ContentType=content_type,
                IfNoneMatch="*")        # never overwrite
        except (ClientError, BotoCoreError) as exc:
            raise BlobStorageError(f"could not write blob: {exc}") from exc
        return f"{SCHEME}:{key}"

    def get(self, ref: str, *, org_id: uuid.UUID,
            company_id: uuid.UUID) -> bytes:
        key = self._key_for_ref(ref, org_id, company_id)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            if _is_missing(exc):
                raise BlobNotFound("blob not found") from exc
            raise BlobStorageError(f"could not read blob: {exc}") from exc
        except BotoCoreError as exc:
            raise BlobStorageError(f"could not read blob: {exc}") from exc

    def exists(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> bool:
        key = self._key_for_ref(ref, org_id, company_id)
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if _is_missing(exc):
                return False
            raise BlobStorageError(f"could not check blob: {exc}") from exc
        except BotoCoreError as exc:
            raise BlobStorageError(f"could not check blob: {exc}") from exc
        return True

    def delete(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> None:
        key = self._key_for_ref(ref, org_id, company_id)
        try:                            # S3 treats a missing key as success
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except (ClientError, BotoCoreError) as exc:
            raise BlobStorageError(f"could not delete blob: {exc}") from exc

    def presigned_get_url(self, ref: str, ttl: int, *, org_id: uuid.UUID,
                          company_id: uuid.UUID,
                          download_name: str | None = None,
                          content_type: str | None = None) -> str:
        key = self._key_for_ref(ref, org_id, company_id)
        if not 0 < ttl <= MAX_PRESIGN_TTL:
            raise ValueError(f"ttl must be 1..{MAX_PRESIGN_TTL} seconds")
        params = {"Bucket": self._bucket, "Key": key}
        if download_name is not None:
            params["ResponseContentDisposition"] = content_disposition(
                download_name)
        if content_type:
            params["ResponseContentType"] = content_type
        try:
            return self._client.generate_presigned_url(
                "get_object", Params=params, ExpiresIn=ttl)
        except (ClientError, BotoCoreError) as exc:
            raise BlobStorageError(f"could not sign blob URL: {exc}") from exc
