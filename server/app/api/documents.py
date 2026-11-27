"""Extraction, GSTR-2A import, reconciliation and recompute endpoints.

Made tenant-aware (B4): every request runs under the active company (RLS +
``use_company`` so classify/exporters post into that company's books, never the
process-global seed), requires the right permission, and each uploaded file is
persisted as a company-scoped ``documents`` row carrying its extraction result.
The extraction/accounting logic itself is unchanged (P5) — only orchestration
gained the tenant context and the document write.
"""
from __future__ import annotations

import uuid
from typing import Annotated, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse

from app.deps import get_document_repo, get_extractor
from app.domain import gstr2a
from app.domain.classify import classify
from app.domain.config import CompanyConfig, use_company
from app.domain.reconcile import reconcile
from app.ports.invoice_extractor import InvoiceExtractor
from app.ports.session_store import SessionData
from app.services import authz
from app.services.extraction import (flag_duplicates, flag_stock_conflicts,
                                     process_file, recompute)
from shared.models import Exception_, Invoice

from .schemas import InvoiceBatch
from .security import (active_company_cfg, get_current_session,
                       require_permission, tenant_context)

router = APIRouter(prefix="/api/v1", tags=["documents"])

Extractor = Annotated[InvoiceExtractor, Depends(get_extractor)]
Company = Annotated[CompanyConfig, Depends(active_company_cfg)]
WriteCtx = Annotated[SessionData, Depends(tenant_context)]


def _persist(docs, session: SessionData, filename: str,
             invoices: List[Invoice], status_: str, kind: str) -> None:
    docs.create(org_id=session.active_org_id,
                company_id=session.active_company_id, filename=filename,
                kind=kind, status=status_, created_by=session.user_id,
                extraction_json={"invoices": [i.model_dump() for i in invoices]})


# ---- extraction ------------------------------------------------------------
@router.post("/extract")
def extract(extractor: Extractor, company: Company, session: WriteCtx,
            _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
            docs=Depends(get_document_repo),
            files: List[UploadFile] = File(...)):
    """Read each uploaded file into classified invoices, scoped to the active
    company, and persist one ``documents`` row per file."""
    per_file: list[tuple[str, List[Invoice], str]] = []
    with use_company(company):
        for f in files:
            data = f.file.read()
            try:
                invs = process_file(extractor, data, f.filename)
                per_file.append((f.filename, invs, "extracted"))
            except Exception as exc:  # noqa: BLE001 - surface as a per-file error
                inv = Invoice(source_file=f.filename, direction="unknown")
                inv.exceptions.append(Exception_(
                    code="EXTRACTION_FAILED", severity="error",
                    message=f"Could not process file: {exc}"))
                per_file.append((f.filename, [inv], "failed"))
        all_invoices = [i for _, invs, _ in per_file for i in invs]
        flag_duplicates(all_invoices)
        flag_stock_conflicts(all_invoices)
    for filename, invs, st in per_file:
        _persist(docs, session, filename, invs, st, kind="invoice")
    return JSONResponse([i.model_dump() for i in all_invoices])


# ---- GSTR-2A import (SOP 11.3) ---------------------------------------------
@router.post("/import/gstr2a")
def import_gstr2a(company: Company, session: WriteCtx,
                  _perm=Depends(require_permission(authz.DOCUMENTS_WRITE)),
                  docs=Depends(get_document_repo),
                  files: List[UploadFile] = File(...)):
    """Ingest GSTR-2A Excel downloads as money-only purchase vouchers."""
    per_file: list[tuple[str, List[Invoice]]] = []
    with use_company(company):
        for f in files:
            data = f.file.read()
            try:
                rows = gstr2a.parse_gstr2a(data, f.filename)
            except Exception as exc:  # noqa: BLE001
                inv = Invoice(source_file=f.filename, source="gstr2a",
                              direction="purchase")
                inv.exceptions.append(Exception_(
                    code="GSTR2A_PARSE_FAILED", severity="error",
                    message=f"Could not read GSTR-2A workbook: {exc}"))
                per_file.append((f.filename, [inv]))
                continue
            if not rows:
                inv = Invoice(source_file=f.filename, source="gstr2a",
                              direction="purchase")
                inv.exceptions.append(Exception_(
                    code="GSTR2A_NO_ROWS", severity="error",
                    message="No B2B rows could be mapped in this workbook. Check "
                            "that it is an unmodified GSTR-2A download from the "
                            "GST portal."))
                per_file.append((f.filename, [inv]))
                continue
            per_file.append((f.filename, [classify(r) for r in rows]))
        all_invoices = [i for _, invs in per_file for i in invs]
        flag_duplicates(all_invoices)
        flag_stock_conflicts(all_invoices)
    for filename, invs in per_file:
        _persist(docs, session, filename, invs, "extracted", kind="gstr2a")
    return JSONResponse([i.model_dump() for i in all_invoices])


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


@router.get("/documents/{document_id}")
def get_document(document_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
                 docs=Depends(get_document_repo)):
    d = docs.get(document_id)
    if d is None:          # RLS hides other tenants' rows → they read as 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return {"id": str(d.id), "filename": d.filename, "kind": d.kind,
            "status": d.status, "extraction": d.extraction_json,
            "created_at": d.created_at.isoformat() if d.created_at else None}
