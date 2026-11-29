"""Extraction, GSTR-2A import, reconciliation and recompute endpoints.

Made tenant-aware (B4): every request runs under the active company (RLS +
``use_company`` so classify/exporters post into that company's books, never the
process-global seed), requires the right permission, and each uploaded file is
persisted as a company-scoped ``documents`` row carrying its extraction result.
The extraction/accounting logic itself is unchanged (P5) — only orchestration
gained the tenant context and the document write.

Plan 0005: uploads are checked by content before anything reads them and the
original bytes are kept (D0, ADR-0022); upload responses carry each file's
document id, a reviewed reading can be saved back onto it (D1.0), and the bridge
route turns that reading into draft vouchers without posting them (D1.2). The
same invoice file sent to a company again returns the document it already has
(D1.3).
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass
from typing import Annotated, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse

from app.deps import (get_account_group_repo, get_blob_storage,
                      get_document_repo, get_extractor,
                      get_financial_period_repo, get_financial_year_repo,
                      get_ledger_repo, get_on_rollback, get_party_repo,
                      get_savepoint, get_settings, get_voucher_repo,
                      get_voucher_type_repo)
from app.domain import document_status, gstr2a, upload_types
from app.domain.classify import classify
from app.domain.config import CompanyConfig, use_company
from app.domain.reconcile import reconcile
from app.ports import dto
from app.ports.blob_storage import BlobStorage, BlobStorageError
from app.ports.invoice_extractor import InvoiceExtractor
from app.ports.session_store import SessionData
from app.services import (authz, document_review, document_storage,
                          extraction_bridge)
from app.services.extraction import (extraction_payload, flag_duplicates,
                                     flag_stock_conflicts, process_file,
                                     recompute)
from app.settings import Settings
from shared.models import Exception_, Invoice

from .schemas import (BridgeResultOut, InvoiceBatch, ReviewedExtractionIn,
                      UploadResultOut)
from .security import (active_company_cfg, get_current_session,
                       require_permission, tenant_context)

router = APIRouter(prefix="/api/v1", tags=["documents"])
_log = logging.getLogger(__name__)

Extractor = Annotated[InvoiceExtractor, Depends(get_extractor)]
Company = Annotated[CompanyConfig, Depends(active_company_cfg)]
WriteCtx = Annotated[SessionData, Depends(tenant_context)]


_FILENAME_MAX = 512                              # documents.filename
_INVOICE_TYPES = (upload_types.PDF, upload_types.PNG, upload_types.JPG)
_GSTR2A_TYPES = (upload_types.XLSX,)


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


def _persist(docs, blobs: BlobStorage, on_rollback, session: SessionData,
             results: List[tuple[_Upload, List[Invoice], str]],
             kind: str) -> List[dict]:
    """Save one document (row + original bytes) per file and return its upload
    response entry. A storage failure fails the whole request: the raised error rolls
    the transaction back and removes any bytes already stored."""
    documents = []
    for upload, invoices, status_ in results:
        try:
            document = document_storage.create_document_with_original(
                docs, blobs, on_rollback=on_rollback,
                org_id=session.active_org_id,
                company_id=session.active_company_id,
                filename=upload.filename, data=upload.data,
                file_type=upload.file_type, kind=kind, status=status_,
                created_by=session.user_id,
                extraction_json=extraction_payload(invoices))
        except BlobStorageError as exc:
            _log.error("could not store an uploaded original", exc_info=True)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Could not store the uploaded file; nothing was saved") from exc
        documents.append(_upload_entry(
            document, [i.model_dump() for i in invoices]))
    return documents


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


# ---- extraction ------------------------------------------------------------
@router.post("/extract", response_model=UploadResultOut,
             responses=_UPLOAD_ERRORS)
def extract(extractor: Extractor, company: Company, session: WriteCtx,
            _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
            docs=Depends(get_document_repo),
            blobs: BlobStorage = Depends(get_blob_storage),
            on_rollback=Depends(get_on_rollback),
            settings: Settings = Depends(get_settings),
            files: List[UploadFile] = File(...)):
    """Read each uploaded PDF / PNG / JPEG into classified invoices, scoped to
    the active company, and keep one document (reading + original) per file.

    A file the company already holds (same bytes) is not read or saved again:
    its entry is the existing document, with ``duplicate: true``. A document
    whose extraction ``failed`` does not count, so that file can be retried.

    **Response changed (D1.0.2):** was a flat ``Invoice[]``; now
    ``{documents: [{id, filename, status, invoices, duplicate}]}``."""
    uploads = _read_uploads(files, _INVOICE_TYPES, settings)
    digests = [document_storage.content_digest(u.data) for u in uploads]
    stored = document_storage.find_stored_uploads(
        docs, session.active_company_id, digests, kind="invoice")
    results: list[tuple[_Upload, List[Invoice], str]] = []
    # per file, in order: (index into results, or None if stored; is a repeat)
    slots: list[tuple[int | None, bool]] = []
    read_at: dict[str, int] = {}                 # read earlier in this request
    with use_company(company):
        for u, digest in zip(uploads, digests):
            if digest in stored or digest in read_at:
                slots.append((read_at.get(digest), True))
                continue
            slots.append((len(results), False))
            try:
                invs = process_file(extractor, u.data, u.filename)
                results.append((u, invs, document_status.EXTRACTED))
                read_at[digest] = len(results) - 1
            except Exception as exc:  # noqa: BLE001 - surface as a per-file error
                inv = Invoice(source_file=u.filename, direction="unknown")
                inv.exceptions.append(Exception_(
                    code="EXTRACTION_FAILED", severity="error",
                    message=f"Could not process file: {exc}"))
                results.append((u, [inv], document_status.FAILED))
        all_invoices = [i for _, invs, _ in results for i in invs]
        flag_duplicates(all_invoices)
        flag_stock_conflicts(all_invoices)
    saved = _persist(docs, blobs, on_rollback, session, results,
                     kind="invoice")

    # one entry per file, in upload order
    entries = [
        {**(_stored_entry(stored[digest]) if at is None else saved[at]),
         "duplicate": repeat}
        for digest, (at, repeat) in zip(digests, slots)]
    return JSONResponse({"documents": entries})


# ---- GSTR-2A import (SOP 11.3) ---------------------------------------------
@router.post("/import/gstr2a", response_model=UploadResultOut,
             responses=_UPLOAD_ERRORS)
def import_gstr2a(company: Company, session: WriteCtx,
                  _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
                  docs=Depends(get_document_repo),
                  blobs: BlobStorage = Depends(get_blob_storage),
                  on_rollback=Depends(get_on_rollback),
                  settings: Settings = Depends(get_settings),
                  files: List[UploadFile] = File(...)):
    """Read GSTR-2A Excel downloads into money-only purchase rows. They are
    reconciliation input (``/reconcile``) and are never bridged into vouchers.

    **Response changed (D1.0.2):** was a flat ``Invoice[]``; now
    ``{documents: [{id, filename, status, invoices, duplicate}]}``
    (``duplicate`` is always false here)."""
    uploads = _read_uploads(files, _GSTR2A_TYPES, settings)
    results: list[tuple[_Upload, List[Invoice], str]] = []

    def _failed(u: _Upload, code: str, message: str) -> None:
        inv = Invoice(source_file=u.filename, source="gstr2a",
                      direction="purchase")
        inv.exceptions.append(Exception_(
            code=code, severity="error", message=message))
        results.append((u, [inv], document_status.FAILED))

    with use_company(company):
        for u in uploads:
            try:
                rows = gstr2a.parse_gstr2a(u.data, u.filename)
            except Exception as exc:  # noqa: BLE001
                _failed(u, "GSTR2A_PARSE_FAILED",
                        f"Could not read GSTR-2A workbook: {exc}")
                continue
            if not rows:
                _failed(u, "GSTR2A_NO_ROWS",
                        "No B2B rows could be mapped in this workbook. Check "
                        "that it is an unmodified GSTR-2A download from the "
                        "GST portal.")
                continue
            results.append((u, [classify(r) for r in rows],
                            document_status.EXTRACTED))
        all_invoices = [i for _, invs, _ in results for i in invs]
        flag_duplicates(all_invoices)
        flag_stock_conflicts(all_invoices)
    return JSONResponse({"documents": _persist(
        docs, blobs, on_rollback, session, results, kind="gstr2a")})


# ---- GSTR-2A vs books reconciliation (SOP 12) ------------------------------
@router.post("/reconcile")
def reconcile_batch(batch: InvoiceBatch, company: Company,
                    _ctx: WriteCtx,
                    _perm=Depends(require_permission(authz.DOCUMENTS_READ))):
    with use_company(company):
        return JSONResponse(reconcile(batch.invoices).model_dump())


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
@router.get("/documents")
def list_documents(session: WriteCtx,
                   _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                   docs=Depends(get_document_repo)):
    """Documents for the active company. RLS scopes the query, so a user in
    company A can never see company B's documents."""
    rows = docs.list_for_company(session.active_company_id)
    return {"documents": [
        {"id": str(d.id), "filename": d.filename, "kind": d.kind,
         "status": d.status, "created_at": d.created_at.isoformat()
         if d.created_at else None} for d in rows]}


def _document_detail(d: dto.Document, voucher_repo) -> dict:
    linked = voucher_repo.list_for_source_document(
        company_id=d.company_id, source_document_id=d.id)
    return {"id": str(d.id), "filename": d.filename, "kind": d.kind,
            "status": d.status, "extraction": d.extraction_json,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "vouchers": [
                {"id": str(v.id), "status": v.status, "number": v.number,
                 "source_item_key": v.source_item_key,
                 "voucher_type_id": str(v.voucher_type_id),
                 "reversal_voucher_id": None if v.reversal_voucher_id is None
                 else str(v.reversal_voucher_id)}
                for v in linked]}


@router.get("/documents/{document_id}")
def get_document(document_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                 docs=Depends(get_document_repo),
                 voucher_repo=Depends(get_voucher_repo)):
    """One document: its reading, status and the vouchers made from it."""
    d = docs.get(document_id)
    if d is None:          # RLS hides other tenants' rows → they read as 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return _document_detail(d, voucher_repo)


@router.put("/documents/{document_id}/extraction", responses={
    404: {"description": "No such document in the active company"},
    409: {"description": "The document's status does not allow review"},
    422: {"description": "Wrong invoice count, or not an invoice document"}})
def save_reviewed_extraction(
        document_id: uuid.UUID, body: ReviewedExtractionIn, company: Company,
        session: WriteCtx,
        _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
        docs=Depends(get_document_repo),
        voucher_repo=Depends(get_voucher_repo)):
    """Save the human-reviewed reading. Send one entry per stored invoice, in
    the stored order; only printed fields are taken, and tax, journal and
    warnings are recomputed on the server. Existing vouchers are not changed."""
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
    return _document_detail(d, voucher_repo)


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
        voucher_repo=Depends(get_voucher_repo),
        voucher_type_repo=Depends(get_voucher_type_repo),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        fy_repo=Depends(get_financial_year_repo),
        period_repo=Depends(get_financial_period_repo)):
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
        financial_year_repo=fy_repo, period_repo=period_repo)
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
