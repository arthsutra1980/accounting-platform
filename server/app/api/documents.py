"""Extraction and recompute endpoints.

The v1 GSTR-2A import and ``/reconcile`` were retired in plan 0018 D6 (D-C8);
GSTR-2A files now go to ``/gst/recon/runs``. Documents of kind ``gstr2a`` stored
before that stay readable here.

Made tenant-aware (B4): every request runs under the active company (RLS +
``use_company`` so classify/exporters post into that company's books, never the
process-global seed), requires the right permission, and each uploaded file is
persisted as a company-scoped ``documents`` row carrying its extraction result.
The extraction/accounting logic itself is unchanged (P5) — only orchestration
gained the tenant context and the document write.

Plan 0005: uploads are checked by content before anything reads them and the
original bytes are kept (D0, ADR-0022); uploads are only queued here and read by
the extraction job (plan 0007); upload responses carry each file's document id,
a reviewed reading can be saved back onto it (D1.0), and the bridge
route turns that reading into draft vouchers without posting them (D1.2). The
same invoice file sent to a company again returns the document it already has
(D1.3).

Plan 0008: a document can be discarded (soft, ADR-0022), and a ``failed`` or
``rejected_duplicate`` one (or one stuck ``queued`` / ``processing``)
re-queued to be read again; saving a reviewed reading re-runs the duplicate
check, which also fixes a falsely rejected one.
"""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from functools import partial
from typing import Annotated, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse

from app.deps import (get_account_group_repo, get_blob_storage,
                      get_retention_repo,
                      get_document_repo, get_financial_period_repo,
                      get_financial_year_repo, get_ledger_repo,
                      get_membership_repo, get_on_commit,
                      get_on_rollback, get_party_repo, get_savepoint,
                      get_company_repo, get_platform_settings_repo,
                      get_settings,
                      get_stock_mapping_repo, get_stock_repo, get_task_queue,
                      get_voucher_repo, get_voucher_type_repo)
from app.domain import document_status, upload_types
from app.domain import retention as retention_rules
from app.domain.config import CompanyConfig, use_company
from app.ports import dto
from app.ports.blob_storage import (BlobAccessDenied, BlobNotSupported,
                                    BlobStorage, BlobStorageError)
from app.ports.session_store import SessionData
from app.ports.task_queue import EXTRACT_DOCUMENT_JOB, TaskQueue
from app.services import (authz, document_retention, document_review,
                          document_storage, extraction_bridge, extraction_job,
                          stock_inbox, storage_quota)
from app.services.extraction import (flag_duplicates, flag_stock_conflicts,
                                     recompute)
from app.settings import Settings

from .schemas import (BridgeResultOut, InvoiceBatch, ReviewedExtractionIn,
                      UploadedDocumentOut, UploadResultOut)
from .serializers import (_shown_invoices, document_detail_dict,
                          document_summary_dict,
                          party_gstins_to_check, party_names_to_check)
from .security import (active_company_cfg, get_current_session,
                       get_permissions, require_permission, tenant_context)

router = APIRouter(prefix="/api/v1", tags=["documents"])
_log = logging.getLogger(__name__)

Company = Annotated[CompanyConfig, Depends(active_company_cfg)]
WriteCtx = Annotated[SessionData, Depends(tenant_context)]


_STALE_MINUTES = int(extraction_job.STALE_AFTER.total_seconds() // 60)
_FILENAME_MAX = 512                              # documents.filename
_INVOICE_TYPES = (upload_types.PDF, upload_types.PNG, upload_types.JPG)


@dataclass(frozen=True)
class _Upload:
    filename: str
    data: bytes
    file_type: upload_types.FileType


def _read_uploads(files: List[UploadFile], accepted,
                  settings: Settings) -> List[_Upload]:
    """Read and check every file before any of them is parsed. One refused file
    refuses the whole request, so nothing is saved."""
    too_large = 413                  # content too large
    if len(files) > settings.max_upload_files:
        raise HTTPException(
            too_large, f"At most {settings.max_upload_files} files per upload")
    uploads: List[_Upload] = []
    total = 0
    for f in files:
        name = (f.filename or "")[:_FILENAME_MAX]
        data = f.file.read(settings.max_upload_file_bytes + 1)
        if len(data) > settings.max_upload_file_bytes:
            raise HTTPException(too_large, f"File {name!r} is too large")
        total += len(data)
        if total > settings.max_upload_request_bytes:
            raise HTTPException(too_large, "Upload is too large")
        file_type = upload_types.sniff(data)
        if file_type not in accepted:
            allowed = ", ".join(t.ext for t in accepted)
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"File {name!r} is not an accepted type ({allowed})")
        if file_type == upload_types.XLSX:
            try:
                upload_types.check_workbook(
                    data, max_uncompressed_bytes=(
                        settings.max_xlsx_uncompressed_bytes))
            except upload_types.UnsafeWorkbook as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    f"File {name!r} was refused: {exc}") from exc
        uploads.append(_Upload(name, data, file_type))
    return uploads


def _queue_uploads(docs, blobs: BlobStorage, on_rollback, on_commit,
                   task_queue: TaskQueue, session: SessionData,
                   uploads: List[_Upload], kind: str) -> List[dict]:
    """Save one ``queued`` document (row + original bytes) per file, arrange for
    its extraction job to be enqueued after the commit, and return its upload
    response entry. A storage failure fails the whole request: the raised error
    rolls the transaction back, removes any bytes already stored, and no job is
    enqueued."""
    entries = []
    for upload in uploads:
        try:
            document = document_storage.create_document_with_original(
                docs, blobs, on_rollback=on_rollback,
                org_id=session.active_org_id,
                company_id=session.active_company_id,
                filename=upload.filename, data=upload.data,
                file_type=upload.file_type, kind=kind,
                status=document_status.QUEUED,
                created_by=session.user_id, extraction_json=None)
        except BlobStorageError as exc:
            _log.error("could not store an uploaded original", exc_info=True)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Could not store the uploaded file; nothing was saved") from exc
        # The job reads the row, so it must not start before the commit.
        on_commit(partial(task_queue.enqueue, EXTRACT_DOCUMENT_JOB,
                          extraction_job.extraction_job_payload(document)))
        entries.append(_upload_entry(document, []))
    return entries


def _upload_entry(document: dto.Document, invoices: list) -> dict:
    return {"id": str(document.id), "filename": document.filename,
            "status": document.status, "invoices": invoices,
            "duplicate": False}


def _stored_entry(document: dto.Document) -> dict:
    """The upload entry for a document saved by an earlier request, with its
    current status and reading."""
    reading = document.extraction_json
    stored = reading.get("invoices") if isinstance(reading, dict) else None
    return _upload_entry(document, stored if isinstance(stored, list) else [])


_UPLOAD_ERRORS = {
    413: {"description": "Too many files, or a file / request over the size cap"},
    415: {"description": "A file's content is not an accepted type"},
    503: {"description": "The original could not be stored; nothing was saved"},
}
_EXTRACT_ERRORS = {
    **_UPLOAD_ERRORS,
    409: {"description": "The batch would pass the company's storage limit; "
                         "``detail`` is ``{code: storage_limit_reached, "
                         "message, used_bytes, limit_bytes}`` and nothing was "
                         "saved"},
}


# ---- extraction ------------------------------------------------------------
@router.post("/extract", response_model=UploadResultOut,
             status_code=status.HTTP_202_ACCEPTED, responses=_EXTRACT_ERRORS)
def extract(company: Company, session: WriteCtx,
            _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
            docs=Depends(get_document_repo),
            blobs: BlobStorage = Depends(get_blob_storage),
            on_rollback=Depends(get_on_rollback),
            on_commit=Depends(get_on_commit),
            task_queue: TaskQueue = Depends(get_task_queue),
            settings: Settings = Depends(get_settings),
            companies=Depends(get_company_repo),
            platform_settings=Depends(get_platform_settings_repo),
            files: List[UploadFile] = File(...)):
    """Accept PDF / PNG / JPEG invoices for the active company: keep one
    document (original) per file and queue it to be read. Nothing is read during
    the request; poll ``GET /documents`` until each is ``extracted`` or
    ``failed``.

    A file the company already holds (same bytes) is not saved or queued again:
    its entry is the existing document, with ``duplicate: true``. A document
    whose extraction ``failed`` does not count, so that file can be retried.

    **Response changed (plan 0007):** was 200 with the read invoices; now 202
    with ``status: "queued"`` and empty ``invoices`` for each new document."""
    uploads = _read_uploads(files, _INVOICE_TYPES, settings)
    try:                                   # before anything is stored
        storage_quota.check_upload(
            docs, companies.get(session.active_company_id), platform_settings,
            sum(len(u.data) for u in uploads))
    except storage_quota.LimitReached as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "code": storage_quota.LIMIT_CODE, "message": str(exc),
            "used_bytes": exc.used_bytes,
            "limit_bytes": exc.limit_bytes}) from exc
    digests = [document_storage.content_digest(u.data) for u in uploads]
    stored = document_storage.find_stored_uploads(
        docs, session.active_company_id, digests, kind="invoice")
    new: dict[str, _Upload] = {}                 # first of each unstored file
    # per file, in order: is it a repeat?
    repeats: list[bool] = []
    for u, digest in zip(uploads, digests):
        repeats.append(digest in stored or digest in new)
        if digest not in stored:
            new.setdefault(digest, u)
    queued = dict(zip(new, _queue_uploads(
        docs, blobs, on_rollback, on_commit, task_queue, session,
        list(new.values()), kind="invoice")))

    # one entry per file, in upload order
    entries = [
        {**(_stored_entry(stored[digest]) if digest in stored
            else queued[digest]), "duplicate": repeat}
        for digest, repeat in zip(digests, repeats)]
    return JSONResponse({"documents": entries},
                        status_code=status.HTTP_202_ACCEPTED)


# ---- recompute after edits -------------------------------------------------
@router.post("/recompute")
def recompute_batch(batch: InvoiceBatch, company: Company,
                    _ctx: WriteCtx,
                    _perm=Depends(require_permission(authz.DOCUMENTS_WRITE))):
    with use_company(company):
        out = [recompute(inv) for inv in batch.invoices]
        flag_duplicates(out)
        flag_stock_conflicts(out)
    return JSONResponse([i.model_dump() for i in out])


# ---- document history (tenant-scoped) --------------------------------------
def _stale_ids(docs, rows: List[dto.Document]) -> set[uuid.UUID]:
    """Which of ``rows`` are queued / processing past the stale-job timeout
    (one query, and none when nothing is being read)."""
    reading = [d.id for d in rows
               if d.status in document_status.IN_EXTRACTION]
    wait = docs.extraction_wait(reading,
                                stale_after=extraction_job.STALE_AFTER)
    return {i for i, seconds in wait.items() if seconds == 0}


@router.get("/documents")
def list_documents(session: WriteCtx,
                   _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                   docs=Depends(get_document_repo),
                   voucher_repo=Depends(get_voucher_repo),
                   party_repo=Depends(get_party_repo),
                   company_repo=Depends(get_company_repo),
                   stock_repo=Depends(get_stock_repo),
                   mapping_repo=Depends(get_stock_mapping_repo)):
    """The active company's inbox: one light row per document, with the
    vouchers made from it, whether bridging it would create a party
    (``party_is_new``), whether any line needs a stock item
    (``has_new_item``) and whether it is stuck being read (``stale``: it may
    then be re-queued). The query count does not grow with the number of
    documents, lines or mappings. RLS scopes the queries, so a user in company A can never see
    company B's documents."""
    company_id = session.active_company_id
    rows = docs.list_for_company(company_id)
    linked = defaultdict(list)
    for v in voucher_repo.list_for_source_documents(
            company_id=company_id, source_document_ids=[d.id for d in rows]):
        linked[v.source_document_id].append(v)
    known = party_repo.existing_names(
        company_id, set().union(*map(party_names_to_check, rows)))
    known_gstins = party_repo.existing_gstins(
        company_id, set().union(*map(party_gstins_to_check, rows)))
    stale = _stale_ids(docs, rows)
    ctx = stock_inbox.load_context(
        company_repo=company_repo, stock_repo=stock_repo,
        mapping_repo=mapping_repo, party_repo=party_repo,
        company_id=company_id)
    return {"documents": [
        document_summary_dict(
            d, linked[d.id], known_party_names=known,
            known_party_gstins=known_gstins, stale=d.id in stale,
            has_new_item=stock_inbox.has_new_item(
                _shown_invoices(d), ctx, kind=d.kind))
        for d in rows]}


def _company_finder(company_repo, memberships, session, active_company_id):
    """Plan 0015 A6: GSTIN -> another company of the session's org, as
    ``{id, name}``. ``id`` is None when the caller has no access to it: they
    learn whose invoice it looks like and nothing else."""
    def find(gstin: str) -> dict | None:
        c = company_repo.find_by_gstin(session.active_org_id, gstin)
        if c is None or c.id == active_company_id:
            return None
        member = any(
            m.status == "active" and m.company_id in (None, c.id)
            for m in memberships.list_for_user_in_org(session.user_id,
                                                      session.active_org_id))
        return {"id": str(c.id) if member else None, "name": c.name}
    return find


def _document_detail(d: dto.Document, docs, voucher_repo, party_repo,
                     ledger_repo, stock_ctx, perms, find_company) -> dict:
    linked = voucher_repo.list_for_source_document(
        company_id=d.company_id, source_document_id=d.id)
    original = None
    if (d.status == document_status.REJECTED_DUPLICATE
            and d.party_gstin and d.invoice_number):
        original = docs.find_by_invoice(
            d.company_id, party_gstin=d.party_gstin,
            invoice_number=d.invoice_number, exclude_id=d.id)
    return document_detail_dict(
        d, linked, party_repo.list_for_company(d.company_id), original,
        stale=d.id in _stale_ids(docs, [d]),
        ledgers=ledger_repo.list_for_company(d.company_id) if linked else [],
        stock_ctx=stock_ctx, perms=frozenset(perms),
        find_company=find_company)


def _stock_ctx(company_id, company_repo, stock_repo, mapping_repo, party_repo):
    return stock_inbox.load_context(
        company_repo=company_repo, stock_repo=stock_repo,
        mapping_repo=mapping_repo, party_repo=party_repo,
        company_id=company_id)


@router.get("/documents/{document_id}")
def get_document(document_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                 docs=Depends(get_document_repo),
                 voucher_repo=Depends(get_voucher_repo),
                 party_repo=Depends(get_party_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 company_repo=Depends(get_company_repo),
                 stock_repo=Depends(get_stock_repo),
                 mapping_repo=Depends(get_stock_mapping_repo),
                 membership_repo=Depends(get_membership_repo),
                 perms=Depends(get_permissions)):
    """One document: its reading (``extraction`` as stored, ``invoices`` as the
    inbox shows it), status, the vouchers made from it, whether bridging would
    create each party, why a duplicate was rejected, and whether it is stuck
    being read (``stale``: it may then be re-queued)."""
    d = docs.get(document_id)
    if d is None:          # RLS hides other tenants' rows → they read as 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return _document_detail(
        d, docs, voucher_repo, party_repo, ledger_repo,
        _stock_ctx(d.company_id, company_repo, stock_repo, mapping_repo,
                   party_repo), perms,
        _company_finder(company_repo, membership_repo, session, d.company_id))


ORIGINAL_URL_TTL = 300                    # seconds a presigned original lives

def _original_answer(code: int, detail) -> JSONResponse:
    """Every answer of the original endpoint is ``no-store``: a presigned URL
    must never be cached, and neither should the reasons it was refused."""
    return JSONResponse({"detail": detail}, status_code=code,
                        headers={"Cache-Control": "no-store"})


@router.get("/documents/{document_id}/original", responses={
    404: {"description": "No such document in the active company (``detail`` "
                         "a string), or ``detail`` is ``{code: no_original | "
                         "not_available_here, message}``"},
    410: {"description": "Deleted under the retention policy: ``detail`` is "
                         "``{code: original_deleted, message, deleted_on}``"},
    503: {"description": "``detail`` is ``{code: storage_unavailable, "
                         "message}``"}})
def get_original(document_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                 docs=Depends(get_document_repo),
                 blobs: BlobStorage = Depends(get_blob_storage)):
    """A short-lived presigned URL of the stored original (plan 0021 AC1). The
    ref comes from the RLS-loaded row, never from the client, and the adapter
    re-checks it against the tenant prefix. Viewing is not audited."""
    d = docs.get(document_id)
    if d is None:          # RLS hides other tenants' rows → they read as 404
        return _original_answer(status.HTTP_404_NOT_FOUND, "Document not found")
    if d.storage_ref is None:
        if d.original_deleted_at is None:
            return _original_answer(status.HTTP_404_NOT_FOUND, {
                "code": "no_original",
                "message": "No original was kept for this document. It was "
                           "uploaded before originals were stored."})
        day = retention_rules.ist_date(d.original_deleted_at)
        return _original_answer(status.HTTP_410_GONE, {
            "code": "original_deleted",
            "message": f"The original was deleted on "
                       f"{retention_rules.format_day(day)} under the "
                       f"document retention policy.",
            "deleted_on": day.isoformat()})
    try:
        url = blobs.presigned_get_url(
            d.storage_ref, ORIGINAL_URL_TTL, org_id=d.org_id,
            company_id=d.company_id, download_name=d.filename,
            content_type=d.content_type)
    except BlobNotSupported:
        return _original_answer(status.HTTP_404_NOT_FOUND, {
            "code": "not_available_here",
            "message": "Original isn't available in this environment."})
    except BlobStorageError as exc:
        # BlobAccessDenied means the stored ref is malformed or foreign: a bug
        # or tampering, not an outage.
        _log.log(logging.ERROR if isinstance(exc, BlobAccessDenied)
                 else logging.WARNING,
                 "original of document %s could not be signed: %s", d.id, exc)
        return _original_answer(status.HTTP_503_SERVICE_UNAVAILABLE, {
            "code": "storage_unavailable",
            "message": "The original can't be opened right now. Try again "
                       "in a minute."})
    return JSONResponse(
        {"url": url, "content_type": d.content_type, "filename": d.filename,
         "byte_size": d.byte_size, "expires_in": ORIGINAL_URL_TTL},
        headers={"Cache-Control": "no-store"})


@router.put("/documents/{document_id}/extraction", responses={
    404: {"description": "No such document in the active company"},
    409: {"description": "The document's status does not allow review "
                         "(``detail`` is a message), or the edited invoice is "
                         "already in another document: ``detail`` is "
                         "``{code: \"duplicate\", message, original: {id, "
                         "filename, status}}`` and nothing was saved"},
    422: {"description": "Wrong invoice count, or not an invoice document "
                         "(``detail`` is a message); or a "
                         "``rejected_duplicate`` document was saved without a "
                         "supplier GSTIN and invoice number: ``detail`` is "
                         "``{code: \"identity_required\", message}`` and "
                         "nothing was saved"}})
def save_reviewed_extraction(
        document_id: uuid.UUID, body: ReviewedExtractionIn, company: Company,
        session: WriteCtx,
        _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
        docs=Depends(get_document_repo),
        voucher_repo=Depends(get_voucher_repo),
        party_repo=Depends(get_party_repo),
        ledger_repo=Depends(get_ledger_repo),
        company_repo=Depends(get_company_repo),
        stock_repo=Depends(get_stock_repo),
        mapping_repo=Depends(get_stock_mapping_repo),
        membership_repo=Depends(get_membership_repo),
        perms=Depends(get_permissions),
        retention=Depends(get_retention_repo)):
    """Save the human-reviewed reading. Send one entry per stored invoice, in
    the stored order; only printed fields are taken, and tax, journal and
    warnings are recomputed on the server. Existing vouchers are not changed.

    The duplicate check runs again on the edited supplier GSTIN + invoice
    number: if another live document already holds that invoice, the save is
    refused (409, ``code: "duplicate"``). This is also how a
    ``rejected_duplicate`` document is fixed without reading it again: once
    its corrected identity is clean it is saved as ``reviewed``. Its GSTIN
    and invoice number must then both be filled in, or the save is refused
    (422, ``code: "identity_required"``) and it stays rejected."""
    # A null top-level field means "unchanged". Items are replaced as a whole,
    # keeping each line's own nulls.
    edits = [{k: v for k, v in inv.model_dump(exclude_unset=True).items()
              if v is not None} for inv in body.invoices]
    try:
        with use_company(company):
            d = document_review.save_reviewed_extraction(
                docs, document_id, edits)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Document not found") from exc
    except document_status.InvalidTransition as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except document_review.ReviewRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except document_review.IdentityRequired as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {
            "code": "identity_required", "message": str(exc)}) from exc
    except document_review.DuplicateInvoice as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "code": "duplicate", "message": str(exc),
            "original": {"id": str(exc.original.id),
                         "filename": exc.original.filename,
                         "status": exc.original.status}}) from exc
    # Fix & re-check moves a rejected duplicate to reviewed: no longer a
    # 30-day upload (plan 0021).
    document_retention.restamp(retention, d.company_id, d.id)
    return _document_detail(
        d, docs, voucher_repo, party_repo, ledger_repo,
        _stock_ctx(d.company_id, company_repo, stock_repo, mapping_repo,
                   party_repo), perms,
        _company_finder(company_repo, membership_repo, session, d.company_id))


# ---- discard / re-queue (plan 0008, BE2) -----------------------------------
def _lock_own_document(docs, document_id: uuid.UUID,
                       session: SessionData) -> dto.Document:
    """The active company's document, row-locked; anything else is a 404."""
    d = docs.get_for_update(document_id)
    if d is None or d.company_id != session.active_company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return d


@router.delete("/documents/{document_id}",
               status_code=status.HTTP_204_NO_CONTENT, responses={
    404: {"description": "No such document in the active company"},
    409: {"description": "The document has been (partially) bridged"}})
def discard_document(document_id: uuid.UUID, session: WriteCtx,
                     _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
                     docs=Depends(get_document_repo),
                     retention=Depends(get_retention_repo)):
    """Soft-discard a document: it leaves the inbox and no longer counts as a
    duplicate, so the same file or invoice can be added again. The row and the
    stored original are kept as audit evidence. A (partially) bridged document
    is refused. Discarding twice is harmless."""
    d = _lock_own_document(docs, document_id, session)
    if d.discarded_at is not None:
        return
    if not docs.discard(d.id, refused_from=document_status.UNDISCARDABLE):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"a {d.status!r} document cannot be discarded")
    document_retention.restamp(retention, d.company_id, d.id)


@router.post("/documents/{document_id}/requeue",
             response_model=UploadedDocumentOut,
             status_code=status.HTTP_202_ACCEPTED, responses={
    404: {"description": "No such document in the active company"},
    409: {"description": "Not failed / rejected_duplicate / stale, discarded, "
                         "or no stored original (``detail`` is a message); or "
                         "queued / processing and not stale yet: ``detail`` "
                         "is ``{code: \"still_processing\", message, "
                         "retry_after_seconds}`` and nothing changed"}})
def requeue_document(document_id: uuid.UUID, session: WriteCtx,
                     _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
                     docs=Depends(get_document_repo),
                     on_commit=Depends(get_on_commit),
                     task_queue: TaskQueue = Depends(get_task_queue),
                     retention=Depends(get_retention_repo)):
    """Queue a ``failed`` or ``rejected_duplicate`` document to be read again,
    with a fresh retry budget. Its old reading is cleared; poll
    ``GET /documents`` as after an upload. The duplicate check runs again, so a
    duplicate stays rejected while the original is still in the inbox.

    A ``queued`` / ``processing`` document is re-queued only once it is
    ``stale`` (untouched for 30 minutes: its job looks lost, the same rule the
    stale sweep uses). It keeps its attempt count, so a late result from the
    abandoned job is dropped. Before that the answer is 409 with
    ``code: "still_processing"`` and ``retry_after_seconds``."""
    d = _lock_own_document(docs, document_id, session)
    if d.discarded_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "a discarded document cannot be re-queued")
    if d.storage_ref is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "this document has no stored original to read; upload it again")
    if not extraction_job.requeue_document(
            docs=docs, retention=retention, on_commit=on_commit,
            queue=task_queue, document=d,
            allowed_from=document_status.REQUEUEABLE,
            stale_after=extraction_job.STALE_AFTER):
        if d.status in document_status.IN_EXTRACTION:
            wait = docs.extraction_wait(
                [d.id], stale_after=extraction_job.STALE_AFTER)
            raise HTTPException(status.HTTP_409_CONFLICT, {
                "code": "still_processing",
                "message": "This document is still being read. It can be "
                           "re-queued once it has been stuck for "
                           f"{_STALE_MINUTES} minutes.",
                "retry_after_seconds": max(wait.get(d.id, 1), 1)})
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"a {d.status!r} document cannot be re-queued")
    return JSONResponse(
        {"id": str(d.id), "filename": d.filename,
         "status": document_status.QUEUED, "invoices": [],
         "duplicate": False}, status_code=status.HTTP_202_ACCEPTED)


# ---- reviewed reading → draft vouchers (plan 0005, D1.2) --------------------
def _item_dict(item: extraction_bridge.ItemResult) -> dict:
    out = asdict(item)
    if item.voucher_id is not None:
        out["voucher_id"] = str(item.voucher_id)
    return out


@router.post("/documents/{document_id}/bridge",
             response_model=BridgeResultOut, responses={
    404: {"description": "No such document in the active company"},
    409: {"description": "The document's status does not allow bridging"},
    413: {"description": "The document holds too many invoices"},
    422: {"description": "Never bridged (GSTR-2A, not an invoice, failed), or "
                         "no invoice in it can be bridged"}})
def bridge_reviewed_document(
        document_id: uuid.UUID, company: Company, session: WriteCtx,
        _write=Depends(require_permission(authz.VOUCHERS_WRITE)),
        _read=Depends(require_permission(authz.DOCUMENTS_READ)),
        savepoint=Depends(get_savepoint),
        docs=Depends(get_document_repo),
        company_repo=Depends(get_company_repo),
        stock_repo=Depends(get_stock_repo),
        mapping_repo=Depends(get_stock_mapping_repo),
        voucher_repo=Depends(get_voucher_repo),
        voucher_type_repo=Depends(get_voucher_type_repo),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        fy_repo=Depends(get_financial_year_repo),
        period_repo=Depends(get_financial_period_repo),
        retention=Depends(get_retention_repo)):
    """Make a **draft** voucher from each invoice in the document's saved
    reading; nothing is posted. Answers 200 with one result per invoice, so some
    can fail while the rest are saved. Calling it again never changes a voucher:
    live ones come back as ``existing`` with their current status, a deleted
    draft is made again, a cancelled voucher is reported as a
    ``VOUCHER_CANCELLED`` error (with its id) and not replaced, and the other
    invoices are retried."""
    d = docs.get(document_id)
    # RLS hides other tenants; the company check backs it up, because foreign-key
    # checks bypass RLS and would not stop a voucher naming a foreign document.
    if d is None or d.company_id != session.active_company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    ports = extraction_bridge.BridgePorts(
        document_repo=docs, voucher_repo=voucher_repo,
        voucher_type_repo=voucher_type_repo, ledger_repo=ledger_repo,
        account_group_repo=group_repo, party_repo=party_repo,
        financial_year_repo=fy_repo, period_repo=period_repo,
        stock_repo=stock_repo, mapping_repo=mapping_repo,
        company_repo=company_repo, retention_repo=retention)
    try:
        with use_company(company):
            items = extraction_bridge.bridge_document(
                d, ports, savepoint=savepoint, created_by=session.user_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Document not found") from exc
    except document_status.InvalidTransition as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except extraction_bridge.TooManyInvoices as exc:
        raise HTTPException(413, str(exc)) from exc
    except extraction_bridge.DocumentNotBridgeable as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            str(exc)) from exc
    except extraction_bridge.NothingToBridge as exc:
        detail = {"message": str(exc),
                  "items": [_item_dict(i) for i in exc.items]}
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail) from exc
    return {"items": [_item_dict(i) for i in items]}
