"""The extraction job (plan 0007): turn a ``queued`` document into a reading.

One handler for both queues (inline and RQ). It claims the document, reads the
stored original through the extractor, classifies under the document's company,
and saves the result: ``extracted``, or ``rejected_duplicate`` when the company
already holds that invoice (plan 0008). No transaction is held while the file is being read, and
the final write only lands if this run still owns the claim.

A failed attempt hands the document back as ``queued`` and raises, so the queue
retries it; the last attempt of the budget marks it ``failed`` with a user-safe
message and raises, so the queue dead-letters it. A document discarded (or
taken over by a re-queue) while it was being read keeps nothing from this
attempt, which then ends without an error. ORM-free (P3).
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import (Any, Callable, Collection, ContextManager, List, Mapping,
                    Optional, Tuple)

from app.domain import document_status, gstr2a
from app.domain.classify import classify
from app.domain.config import (CompanyConfig, company_config_from_fields,
                               use_company)
from app.ports import dto
from app.ports.blob_storage import BlobStorage
from app.ports.company_repo import CompanyRepo
from app.ports.document_repo import DocumentRepo
from app.ports.invoice_extractor import InvoiceExtractor
from app.ports.org_repo import OrgRepo
from app.ports.retention_repo import RetentionRepo
from app.ports.task_queue import (EXTRACT_DOCUMENT_JOB, MAX_RETRIES,
                                  ExtractDocumentPayload, TaskQueue)
from app.services import (document_retention, document_storage,
                          image_downscale, suspension)
from app.services.extraction import (document_identity, extraction_payload,
                                     flag_duplicates, flag_stock_conflicts,
                                     process_file)
from shared.models import Exception_, Invoice

_log = logging.getLogger(__name__)

MAX_ATTEMPTS = 1 + MAX_RETRIES
# A job untouched this long is presumed lost (worker crash, dropped enqueue).
# Longer than the queue's job timeout, so a live job is not taken over.
STALE_AFTER = timedelta(minutes=30)

_FAILED_MESSAGE = ("Could not process this file. Upload it again; if it keeps "
                   "failing, check that it opens and is a readable invoice.")


@dataclass(frozen=True)
class ImageLimits:
    """When a stored PNG/JPEG invoice is shrunk after its reading (ADR-0044)."""
    max_edge: int = 2400
    min_bytes: int = 1_500_000


@dataclass(frozen=True)
class JobRepos:
    docs: DocumentRepo
    companies: CompanyRepo
    retention: RetentionRepo
    orgs: OrgRepo


# Opens ONE transaction scoped (RLS) to the given org + company, commits on exit.
UnitOfWork = Callable[[uuid.UUID, uuid.UUID], ContextManager[JobRepos]]


class _Unreadable(Exception):
    """The file itself is the problem, so another attempt cannot help."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def extraction_job_payload(document: dto.Document) -> ExtractDocumentPayload:
    return {"document_id": str(document.id), "org_id": str(document.org_id),
            "company_id": str(document.company_id),
            "storage_ref": document.storage_ref or ""}


def requeue_document(*, docs: DocumentRepo, retention: RetentionRepo,
                     on_commit: Callable[[Callable[[], None]], None],
                     queue: TaskQueue, document: dto.Document,
                     allowed_from: Collection[str],
                     stale_after: Optional[timedelta] = None) -> bool:
    """Send ``document`` back to ``queued`` (``DocumentRepo.requeue``'s rules)
    and enqueue its job. False: its status did not allow it, nothing changed.
    Shared by the company's own re-queue and the platform admin's."""
    if not docs.requeue(document.id, allowed_from=allowed_from,
                        stale_after=stale_after):
        return False
    document_retention.restamp(retention, document.company_id,
                               document.id)                      # → hold
    # The job reads the row, so it must not start before the commit.
    on_commit(partial(queue.enqueue, EXTRACT_DOCUMENT_JOB,
                      extraction_job_payload(document)))
    return True


def company_config(company: dto.Company) -> CompanyConfig:
    return company_config_from_fields(
        name=company.name, gstin=company.gstin, state_code=company.state_code,
        pan=company.pan, registration_type=company.registration_type,
        address=company.address, pincode=company.pincode,
        stock_enabled=company.stock_enabled)


def _failure_payload(document: dto.Document, code: str, message: str) -> dict:
    """The reading stored on a ``failed`` document: why, in user-safe words."""
    gstr = document.kind == "gstr2a"
    invoice = Invoice(source_file=document.filename,
                      direction="purchase" if gstr else "unknown",
                      **({"source": "gstr2a"} if gstr else {}))
    invoice.exceptions.append(
        Exception_(code=code, severity="error", message=message))
    return extraction_payload([invoice])


def _read(document: dto.Document, data: bytes,
          extractor: Callable[[], InvoiceExtractor]) -> List[Invoice]:
    """The classified invoices in one stored file. Run under ``use_company``."""
    if document.kind == "gstr2a":
        try:
            rows = gstr2a.parse_gstr2a(data, document.filename)
        except Exception as exc:
            _log.warning("unreadable GSTR-2A workbook (document %s)",
                         document.id, exc_info=True)
            raise _Unreadable("GSTR2A_PARSE_FAILED",
                              "Could not read this GSTR-2A workbook.") from exc
        if not rows:
            raise _Unreadable(
                "GSTR2A_NO_ROWS",
                "No B2B rows could be mapped in this workbook. Check that it "
                "is an unmodified GSTR-2A download from the GST portal.")
        invoices = [classify(r) for r in rows]
    else:
        invoices = process_file(extractor(), data, document.filename)
    # These see one file only: each file is its own job.
    flag_duplicates(invoices)
    flag_stock_conflicts(invoices)
    return invoices


def run_extraction(payload: Mapping[str, Any], *, work: UnitOfWork,
                   extractor: Callable[[], InvoiceExtractor],
                   blobs: Callable[[], BlobStorage],
                   image_limits: ImageLimits = ImageLimits()) -> None:
    """Handle one ``EXTRACT_DOCUMENT_JOB``. Delivering it again is harmless:
    only a ``queued`` document can be claimed. The bytes are found through the
    tenant-scoped row, never through the payload's ``storage_ref``. While the
    org is suspended the document stays ``queued``, unread (plan 0023 AC4)."""
    document_id = uuid.UUID(payload["document_id"])
    org_id = uuid.UUID(payload["org_id"])
    company_id = uuid.UUID(payload["company_id"])

    with work(org_id, company_id) as repos:
        if suspension.is_org_suspended(repos.orgs.get(org_id)):
            _log.info("extraction job paused: document %s belongs to a "
                      "suspended organization", document_id)
            return
        attempt = repos.docs.claim_extraction(document_id,
                                              company_id=company_id)
    if attempt is None:
        _log.info("extraction job skipped: document %s is not queued",
                  document_id)
        return

    def _write(docs: DocumentRepo, status: str, reading: dict | None,
               identity: Optional[Tuple[str, str]] = None) -> bool:
        """Settle this attempt. False: it no longer owns the document."""
        if docs.settle_extraction(
                document_id, attempt=attempt, status=status,
                extraction_json=reading, identity=identity):
            return True
        current = docs.get(document_id)
        if current is not None and current.discarded_at is not None:
            _log.info("document %s was discarded while being read; attempt "
                      "%s result dropped", document_id, attempt)
        else:
            _log.warning("document %s was taken over; attempt %s result "
                         "dropped", document_id, attempt)
        return False

    def _settle(status: str, reading: dict | None = None) -> bool:
        with work(org_id, company_id) as repos:
            owned = _write(repos.docs, status, reading)
            if owned and status == document_status.FAILED:
                # a failed upload's original is kept 30 days (plan 0021)
                document_retention.restamp(repos.retention, company_id,
                                           document_id)
            return owned

    def _settle_read(invoices: List[Invoice]) -> Optional[str]:
        """Store the reading; returns the status it landed in, or None when
        this attempt no longer owned the document."""
        identity = document_identity(document.kind, invoices)
        status = document_status.EXTRACTED
        # One transaction: the lookup's lock on the identity (shared with a
        # reviewed-reading save) must last until the write commits.
        with work(org_id, company_id) as repos:
            original = None if identity is None else (
                repos.docs.find_by_invoice_for_extraction(
                    company_id, party_gstin=identity[0],
                    invoice_number=identity[1], exclude_id=document_id))
            if original is not None:
                status = document_status.REJECTED_DUPLICATE
                invoices[0].exceptions.append(Exception_(
                    code="DUPLICATE_DOCUMENT", severity="error",
                    message=f"Invoice '{invoices[0].invoice_number}' from "
                            f"GSTIN {identity[0]} was already uploaded as "
                            f"'{original.filename}'."))
            if not _write(repos.docs, status, extraction_payload(invoices),
                          identity):
                return None
            if status == document_status.REJECTED_DUPLICATE:
                document_retention.restamp(repos.retention, company_id,
                                           document_id)
            return status

    document = None
    settled: Optional[str] = None
    try:
        with work(org_id, company_id) as repos:
            document = repos.docs.get(document_id)
            company = repos.companies.get(company_id)
            if document is None or company is None:
                raise LookupError(f"document {document_id} or its company "
                                  f"{company_id} not found")
            data = document_storage.read_original(
                repos.docs, blobs(), document_id, org_id=org_id,
                company_id=company_id)
        # Both reading and classify need the company: the reader tells supplier
        # from buyer by its GSTIN, classify splits intra/inter-state by state.
        with use_company(company_config(company)):
            invoices = _read(document, data, extractor)
        settled = _settle_read(invoices)
    except _Unreadable as exc:
        _settle(document_status.FAILED,
                _failure_payload(document, exc.code, str(exc)))
    except Exception:
        if attempt < MAX_ATTEMPTS:
            owned = _settle(document_status.QUEUED)
        else:
            owned = _settle(document_status.FAILED,
                            None if document is None else _failure_payload(
                                document, "EXTRACTION_FAILED",
                                _FAILED_MESSAGE))
        if not owned:
            # Discarded or taken over (``_write`` said which): a retry would
            # find nothing to claim, so this attempt simply ends.
            return
        _log.exception("extraction attempt %s/%s failed for document %s",
                       attempt, MAX_ATTEMPTS, document_id)
        raise
    if settled == document_status.EXTRACTED and document is not None:
        # strictly after the reading is stored: ``data`` above is what the
        # reader saw, the uncompressed upload
        _shrink_original(document, data, work=work, blobs=blobs,
                         limits=image_limits)


def _shrink_original(document: dto.Document, data: bytes, *, work: UnitOfWork,
                     blobs: Callable[[], BlobStorage],
                     limits: ImageLimits) -> None:
    """ADR-0044: replace a large PNG/JPEG invoice by a smaller JPEG once its
    reading is safely stored. Best effort — any failure keeps the original and
    changes nothing (the reading and status are never touched)."""
    old_ref = document.storage_ref
    if (document.kind != "invoice" or old_ref is None
            or document.content_type not in image_downscale.IMAGE_TYPES):
        return
    store = blobs()
    new_ref: Optional[str] = None
    try:
        smaller = image_downscale.downscale(
            data, max_edge=limits.max_edge, min_bytes=limits.min_bytes)
        if smaller is None:
            return
        new_ref = store.put(document_storage.storage_key(
            document.org_id, document.company_id, document.id, "jpg",
            variant="v"), smaller, "image/jpeg")
        with work(document.org_id, document.company_id) as repos:
            won = repos.docs.replace_original(
                document.id, expected_ref=old_ref, new_ref=new_ref,
                content_type="image/jpeg", byte_size=len(smaller))
        if not won:
            raise LookupError("the stored original changed meanwhile")
    except Exception:  # noqa: BLE001 - never let a copy break a reading
        _log.warning("kept the original image of document %s as uploaded",
                     document.id, exc_info=True)
        if new_ref is not None:
            try:
                store.delete(new_ref, org_id=document.org_id,
                             company_id=document.company_id)
            except Exception:  # noqa: BLE001
                _log.warning("could not remove the unused copy %s", new_ref,
                             exc_info=True)
        return
    try:                                   # only after the commit
        store.delete(old_ref, org_id=document.org_id,
                     company_id=document.company_id)
    except Exception:  # noqa: BLE001
        _log.warning("could not remove the replaced original %s (document %s)",
                     old_ref, document.id, exc_info=True)


def requeue_stale_extractions(*, work: UnitOfWork,
                              companies: List[dto.Company], queue: TaskQueue,
                              stale_after: timedelta = STALE_AFTER) -> int:
    """Recover jobs that were lost: documents ``processing`` (worker died) or
    ``queued`` (job never arrived) for ``stale_after`` are queued again, or
    marked ``failed`` once their attempts are used up. Goes company by company,
    because RLS shows one tenant at a time. Returns how many were re-enqueued.
    The caller passes only companies of active orgs (plan 0023 AC4)."""
    requeued = 0
    for company in companies:
        again: List[dto.Document] = []
        with work(company.org_id, company.id) as repos:
            for document in repos.docs.lock_stale_extractions(
                    company.id, idle_for=stale_after):
                if document.extraction_attempts >= MAX_ATTEMPTS:
                    repos.docs.reset_extraction(
                        document.id, status=document_status.FAILED,
                        extraction_json=_failure_payload(
                            document, "EXTRACTION_FAILED", _FAILED_MESSAGE))
                    document_retention.restamp(repos.retention, company.id,
                                               document.id)
                else:
                    repos.docs.reset_extraction(
                        document.id, status=document_status.QUEUED)
                    again.append(document)
        for document in again:                   # only after the commit
            try:
                queue.enqueue(EXTRACT_DOCUMENT_JOB,
                              extraction_job_payload(document))
                requeued += 1
            except Exception:  # noqa: BLE001 - one document must not stop the rest
                _log.exception("could not re-run extraction of document %s",
                               document.id)
    return requeued
