"""Port: object storage for original document bytes (ADR-0022).

A ``ref`` is ``scheme:key`` (e.g. ``local:org/…/company/…/2026/11/<doc>.pdf``),
so a later R2/S3 adapter can coexist with refs already on ``documents`` rows.

Keys are built only by the server (``services.document_storage.storage_key``),
never from anything a client sent. Every read of an existing object also names
the caller's active org + company, and an adapter refuses a ref outside that
tenant's prefix. That is a second wall behind RLS: the ref itself should only
ever come from an RLS-loaded ``documents`` row.
"""
from __future__ import annotations

import re
import uuid
from typing import Protocol

# No "%", "\", NUL or whitespace, so encoded traversal cannot be spelled at all.
_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


class BlobStorageError(Exception):
    """A storage operation failed. Callers fail closed (ADR-0022: the original
    file is audit evidence, so a document is never saved without it)."""


class BlobNotFound(BlobStorageError):
    """No object exists for the ref."""


class BlobAccessDenied(BlobStorageError):
    """The key or ref is malformed, escapes the store, or belongs to another
    tenant."""


class BlobNotSupported(BlobStorageError):
    """This backend cannot perform the operation."""


def is_safe_key(key: str) -> bool:
    """Whether ``key`` is spelled as plain ``/``-separated segments."""
    return all(_SEGMENT.fullmatch(s) and s not in (".", "..")
               for s in key.split("/"))


def tenant_prefix(org_id: uuid.UUID, company_id: uuid.UUID) -> str:
    """The key prefix every object of one company lives under."""
    return f"org/{org_id}/company/{company_id}/"


class BlobStorage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> str:
        """Store ``data`` under a new ``key`` and return its ``scheme:key`` ref.
        Never overwrites; on failure nothing is left behind."""
        ...

    def get(self, ref: str, *, org_id: uuid.UUID,
            company_id: uuid.UUID) -> bytes: ...

    def exists(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> bool: ...

    def delete(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> None:
        """Remove an object (a missing one is not an error). Used only to undo a
        ``put`` whose transaction rolled back."""
        ...

    def presigned_get_url(self, ref: str, ttl: int, *, org_id: uuid.UUID,
                          company_id: uuid.UUID,
                          download_name: str | None = None,
                          content_type: str | None = None) -> str:
        """A URL that downloads the object without further credentials for
        ``ttl`` seconds (ADR-0022). Anyone holding it can read the file, so
        keep ``ttl`` short. Signing does not check that the object exists.
        ``download_name`` makes the response ``inline`` under that file name
        and ``content_type`` pins its type (plan 0021 AC1); a backend that
        signs no response headers ignores both. Raises ``BlobNotSupported`` on
        a backend that cannot issue one."""
        ...
