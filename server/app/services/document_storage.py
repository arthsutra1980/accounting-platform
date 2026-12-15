"""Keeping a document's original bytes (plan 0005, D0 — ADR-0022).

Owns key construction and the only two paths to the bytes: storing them against
a freshly created ``documents`` row, and reading them back **through** an
RLS-loaded row. No caller ever supplies a key or a ref. ORM-free (P3).
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Callable, Dict, Iterable, Optional

from app.domain.upload_types import ALLOWED_EXTENSIONS, FileType
from app.ports import dto
from app.ports.blob_storage import BlobStorage, tenant_prefix
from app.ports.document_repo import DocumentRepo

_log = logging.getLogger(__name__)

# Registers a callback to run if the current transaction does not commit.
OnRollback = Callable[[Callable[[], None]], None]


def storage_key(org_id: uuid.UUID, company_id: uuid.UUID,
                document_id: uuid.UUID, ext: str,
                *, on: Optional[date] = None,
                variant: Optional[str] = None) -> str:
    """``org/{org}/company/{company}/{yyyy}/{mm}/{document}.{ext}`` (ADR-0022).
    A ``variant`` (``"v"`` for the downscaled copy, plan 0021) is appended to
    the document id: ``{document}-v.{ext}``.

    Every part is server-derived: ids must be real UUIDs and ``ext`` must be a
    sniffed-type extension, never one taken from the client's filename.
    """
    for value in (org_id, company_id, document_id):
        if not isinstance(value, uuid.UUID):
            raise ValueError("storage keys are built from UUIDs only")
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"extension {ext!r} is not an allowed stored type")
    if variant is not None and not variant.isalnum():
        raise ValueError("a storage-key variant is letters and digits only")
    on = on or datetime.now(timezone.utc).date()
    suffix = f"-{variant}" if variant else ""
    return (f"{tenant_prefix(org_id, company_id)}"
            f"{on:%Y}/{on:%m}/{document_id}{suffix}.{ext}")


def content_digest(data: bytes) -> str:
    """The ``documents.content_sha256`` of an uploaded file."""
    return hashlib.sha256(data).hexdigest()


def find_stored_uploads(docs: DocumentRepo, company_id: uuid.UUID,
                        digests: Iterable[str], *,
                        kind: str) -> Dict[str, dto.Document]:
    """Which of these files the company already holds, by digest (D1.3.1).

    Each digest stays locked until the caller's transaction ends, so saving the
    others cannot race an upload of the same bytes. Locked in sorted order, so
    two batches sharing files cannot deadlock.
    """
    found: Dict[str, dto.Document] = {}
    for digest in sorted(set(digests)):
        document = docs.find_by_content_for_upload(
            company_id, content_sha256=digest, kind=kind)
        if document is not None:
            found[digest] = document
    return found


def create_document_with_original(
        docs: DocumentRepo, blobs: BlobStorage, *, on_rollback: OnRollback,
        org_id: uuid.UUID, company_id: uuid.UUID, filename: str, data: bytes,
        file_type: FileType, kind: str, status: str,
        extraction_json: Optional[dict],
        created_by: Optional[uuid.UUID]) -> dto.Document:
    """Create the row, store the bytes, point the row at them — all before the
    caller's transaction commits.

    A storage failure raises ``BlobStorageError``; the caller lets it roll the
    transaction back, so no document exists without its original. If anything
    later rolls back, the stored object is deleted again (best effort).
    """
    document = docs.create(
        org_id=org_id, company_id=company_id, filename=filename, kind=kind,
        status=status, created_by=created_by, extraction_json=extraction_json,
        content_sha256=content_digest(data), byte_size=len(data),
        content_type=file_type.content_type)
    ref = blobs.put(
        storage_key(org_id, company_id, document.id, file_type.ext), data,
        file_type.content_type)

    def _undo() -> None:
        try:
            blobs.delete(ref, org_id=org_id, company_id=company_id)
        except Exception:  # noqa: BLE001 - must not mask the original failure
            _log.warning("orphaned blob left after rollback: %s", ref,
                         exc_info=True)

    on_rollback(_undo)
    return docs.set_storage_ref(document.id, ref)


def read_original(docs: DocumentRepo, blobs: BlobStorage,
                  document_id: uuid.UUID, *, org_id: uuid.UUID,
                  company_id: uuid.UUID) -> bytes:
    """A document's original bytes, for the caller's **active** org + company.

    The ref comes from the RLS-loaded row; the adapter then checks it against
    the same tenant. Raises ``LookupError`` if the document is not visible or
    has no stored original (rows from before D0).
    """
    document = docs.get(document_id)
    if document is None or document.storage_ref is None:
        raise LookupError(f"no stored original for document {document_id}")
    return blobs.get(document.storage_ref, org_id=org_id,
                     company_id=company_id)
