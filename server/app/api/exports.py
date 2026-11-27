"""TallyPrime export endpoints (xlsx / xml) and the reconciliation report.

Scoped to the active company (B4): the exporters stamp the company's name/GSTIN
onto the output, so each export runs under ``use_company`` with the active
company and requires read access. The export logic itself is unchanged (P5).
"""
from __future__ import annotations

import io
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.domain import excel_export, recon_export, xml_export
from app.domain.config import CompanyConfig, use_company
from app.domain.reconcile import reconcile
from app.ports.session_store import SessionData
from app.services import authz
from app.services.extraction import recompute

from .schemas import InvoiceBatch
from .security import active_company_cfg, require_permission, tenant_context

router = APIRouter(prefix="/api/v1/export", tags=["exports"])

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

Company = Annotated[CompanyConfig, Depends(active_company_cfg)]
ReadCtx = Annotated[SessionData, Depends(tenant_context)]
ReadPerm = Depends(require_permission(authz.DOCUMENTS_READ))


def _stream(data: bytes, filename: str, media: str):
    return StreamingResponse(
        io.BytesIO(data), media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/masters-xlsx")
def export_masters_xlsx(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                        _perm=ReadPerm):
    with use_company(company):
        invs = [recompute(i) for i in batch.invoices]
        data = excel_export.build_masters_workbook(invs)
    return _stream(data, "Tally_Masters.xlsx", _XLSX)


@router.post("/vouchers-xlsx")
def export_vouchers_xlsx(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                         _perm=ReadPerm):
    with use_company(company):
        invs = [recompute(i) for i in batch.invoices]
        data = excel_export.build_vouchers_workbook(invs)
    return _stream(data, "Tally_Vouchers.xlsx", _XLSX)


@router.post("/masters-xml")
def export_masters_xml(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                       _perm=ReadPerm):
    with use_company(company):
        invs = [recompute(i) for i in batch.invoices]
        data = xml_export.build_masters_xml(invs).encode("utf-8")
    return _stream(data, "Tally_Masters.xml", "application/xml")


@router.post("/vouchers-xml")
def export_vouchers_xml(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                        _perm=ReadPerm):
    with use_company(company):
        invs = [recompute(i) for i in batch.invoices]
        data = xml_export.build_vouchers_xml(invs).encode("utf-8")
    return _stream(data, "Tally_Vouchers.xml", "application/xml")


@router.post("/recon-xlsx")
def export_recon_xlsx(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                      _perm=ReadPerm):
    with use_company(company):
        data = recon_export.build_recon_workbook(reconcile(batch.invoices))
        filename = recon_export.report_filename("xlsx")
    return _stream(data, filename, _XLSX)


@router.post("/recon-pdf")
def export_recon_pdf(batch: InvoiceBatch, company: Company, _ctx: ReadCtx,
                     _perm=ReadPerm):
    with use_company(company):
        data = recon_export.build_recon_pdf(reconcile(batch.invoices))
        filename = recon_export.report_filename("pdf")
    return _stream(data, filename, "application/pdf")
