"""Nightly cleanup of stored originals (plan 0021 BE5, ADR-0043).

Per company, under its RLS context:

1. **stamp pass** — stored documents with no ``retain_until`` that classify as
   books / short get one (floor: run day + 30). This is also the backfill of
   rows from before the retention columns existed, and of a missed hook.
2. **delete pass** — batches of due ids (``retain_until <= as_of``) taken
   ``FOR UPDATE SKIP LOCKED``. Each row is re-derived under its lock
   (``confirm_due``): a hold, or a date that moved later, restamps and skips —
   a stale stamp can only delay a deletion. Otherwise: delete the object,
   clear ``storage_ref``, set ``original_deleted_at``, write a
   ``document.original_delete`` audit row with no actor. One commit per batch.

Order inside a batch is *object delete → row update + audit → commit*. A crash
between the delete and the commit leaves a row pointing at a missing object;
the next run deletes again (a missing key is success) and records it. A storage
error leaves that row untouched, counts as ``failed`` and the run goes on; the
caller exits non-zero. An original kept by another storage backend
(``BlobNotSupported``) is left untouched too but counts as ``skipped``: this
environment cannot reach it, and that is not an outage (plan 0021 F1).
ORM-free (P3): everything arrives through ports.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, ContextManager, Iterator, List, Optional

from app.domain import retention as rules
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.blob_storage import (BlobNotSupported, BlobStorage,
                                    BlobStorageError)
from app.ports.document_repo import DocumentRepo
from app.ports.retention_repo import RetentionRepo
from app.services import document_retention

_log = logging.getLogger(__name__)

DEFAULT_BATCH = 200
DEFAULT_MAX = 50_000
ENTITY_TYPE = "document"
ACTION = "document.original_delete"


@dataclass(frozen=True)
class CleanupRepos:
    docs: DocumentRepo
    retention: RetentionRepo
    audit: AuditLogRepo


# Opens ONE transaction scoped (RLS) to the given org + company; commits on
# exit (or rolls back when the body raises).
UnitOfWork = Callable[[uuid.UUID, uuid.UUID], ContextManager[CleanupRepos]]


@dataclass
class CleanupSummary:
    companies: int = 0
    stamped: int = 0
    deleted: int = 0
    skipped: int = 0
    failed: int = 0
    bytes_freed: int = 0
    dry_run: bool = False

    def line(self) -> str:
        verb = "would delete" if self.dry_run else "deleted"
        return (f"cleanup_originals{' (dry run)' if self.dry_run else ''}: "
                f"companies={self.companies} stamped={self.stamped} "
                f"{verb}={self.deleted} skipped={self.skipped} "
                f"failed={self.failed} bytes_freed={self.bytes_freed}")


class _DryRun(Exception):
    """Raised at the end of a dry run's unit of work to roll it back."""


@contextmanager
def _rolled_back(work: UnitOfWork, org_id: uuid.UUID,
                 company_id: uuid.UUID) -> Iterator[CleanupRepos]:
    try:
        with work(org_id, company_id) as repos:
            yield repos
            raise _DryRun
    except _DryRun:
        pass


def _storage_key(ref: str) -> str:
    return ref.split(":", 1)[1] if ":" in ref else ref


def _delete_one(repos: CleanupRepos, document: dto.Document, *,
                company: dto.Company, blobs: Optional[BlobStorage],
                as_of: date, now: datetime, summary: CleanupSummary) -> None:
    """One locked row of the delete pass (``blobs`` None = dry run)."""
    ref = document.storage_ref
    if ref is None or document.original_deleted_at is not None:
        summary.skipped += 1                 # changed since it was listed
        return
    if not document_retention.confirm_due(repos.retention, company.id,
                                          document.id, on=as_of):
        summary.skipped += 1
        return
    if blobs is not None:
        try:
            blobs.delete(ref, org_id=company.org_id, company_id=company.id)
        except BlobNotSupported:
            # stored by another backend (e.g. ``local:`` from before R2): this
            # environment can't reach it, which is not a failure (plan 0021 F1)
            _log.info("original of document %s (company %s) is in another "
                      "storage backend; skipped", document.id, company.id)
            summary.skipped += 1
            return
        except BlobStorageError:
            _log.warning("could not delete the original of document %s "
                         "(company %s)", document.id, company.id,
                         exc_info=True)
            summary.failed += 1
            return
    ctx = repos.retention.context(company.id)
    [stamp] = repos.retention.documents([document.id])
    repos.retention.mark_original_deleted(document.id, at=now)
    repos.audit.record(
        org_id=company.org_id, company_id=company.id, actor_user_id=None,
        entity_type=ENTITY_TYPE, entity_id=document.id, action=ACTION,
        after={"retention_class": stamp.retention_class,
               "retain_until": (None if stamp.retain_until is None
                                else stamp.retain_until.isoformat()),
               "years": None if ctx is None else ctx.years,
               "storage_key": _storage_key(ref),
               "byte_size": document.byte_size,
               "as_of": as_of.isoformat()})
    summary.deleted += 1
    summary.bytes_freed += document.byte_size or 0


def _delete_batch(repos: CleanupRepos, company: dto.Company, *,
                  blobs: Optional[BlobStorage], as_of: date, now: datetime,
                  limit: int, seen: List[uuid.UUID],
                  summary: CleanupSummary) -> int:
    """Lock and handle up to ``limit`` due documents; returns how many."""
    ids = repos.retention.lock_due(company.id, as_of=as_of, limit=limit,
                                   exclude=seen)
    seen.extend(ids)       # a failed / skipped row must not be picked again
    for doc_id in ids:
        document = repos.docs.get(doc_id)
        if document is None:
            summary.skipped += 1
            continue
        _delete_one(repos, document, company=company, blobs=blobs,
                    as_of=as_of, now=now, summary=summary)
    return len(ids)


def _company_pass(company: dto.Company, *, work: UnitOfWork,
                  blobs: BlobStorage, as_of: date, now: datetime,
                  dry_run: bool, stamp_only: bool, batch: int, budget: int,
                  summary: CleanupSummary) -> int:
    """Stamp, then delete, for one company; returns the documents handled by
    the delete pass. A dry run does both in ONE transaction that is rolled
    back (nothing deleted, nothing written), so its counts are what a real run
    would do."""
    seen: List[uuid.UUID] = []
    handled = 0

    def stamp(repos: CleanupRepos) -> None:
        summary.stamped += document_retention.stamp_pass(
            repos.retention, company.id, on=as_of).stamped

    if dry_run:
        with _rolled_back(work, company.org_id, company.id) as repos:
            stamp(repos)
            while not stamp_only and handled < budget:
                n = _delete_batch(repos, company, blobs=None, as_of=as_of,
                                  now=now, limit=min(batch, budget - handled),
                                  seen=seen, summary=summary)
                if n == 0:
                    break
                handled += n
        return handled

    with work(company.org_id, company.id) as repos:   # its own commit
        stamp(repos)
    while not stamp_only and handled < budget:
        with work(company.org_id, company.id) as repos:   # one commit a batch
            n = _delete_batch(repos, company, blobs=blobs, as_of=as_of,
                              now=now, limit=min(batch, budget - handled),
                              seen=seen, summary=summary)
        if n == 0:
            break
        handled += n
    return handled


def run_cleanup(*, companies: List[dto.Company], work: UnitOfWork,
                blobs: BlobStorage, as_of: date, dry_run: bool = False,
                stamp_only: bool = False, batch: int = DEFAULT_BATCH,
                max_documents: int = DEFAULT_MAX,
                now: Optional[Callable[[], datetime]] = None
                ) -> CleanupSummary:
    """Stamp and delete across ``companies`` (identity-plane rows), one RLS
    unit of work at a time. ``max_documents`` caps the documents examined by
    the delete pass over the whole run."""
    summary = CleanupSummary(dry_run=dry_run)
    clock = now or (lambda: datetime.now(timezone.utc))
    budget = max_documents
    for company in companies:
        summary.companies += 1
        # a spent cap still stamps (cheap) but deletes nothing more
        used = _company_pass(company, work=work, blobs=blobs, as_of=as_of,
                             now=clock(), dry_run=dry_run,
                             stamp_only=stamp_only, batch=batch,
                             budget=max(budget, 0), summary=summary)
        budget -= used
    return summary
