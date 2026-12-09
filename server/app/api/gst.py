"""GST page API — periods, GSTR-1, GSTR-3B, tax registers, exceptions and their
Excel files (plan 0018 C3, contract C-C2…C-C8).

Read-only and tenant-scoped (``tenant_context``): every route needs
``reports:read`` (same roles as Reports), answers ``Cache-Control: private,
no-store`` and reads only the active company (RLS). Figures come from
``app.services.gst_returns``; this module parses the query, maps errors
(bad period / filter → 422 with a string ``detail``) and serializes: money and
quantities as decimal strings, GST rates as ``"18"``, dates ISO.
"""
from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from app.deps import (get_company_repo, get_financial_year_repo,
                      get_gst_recon_repo, get_ledger_repo, get_party_repo,
                      get_stock_repo, get_voucher_repo)
from app.ports.session_store import SessionData
from app.services import authz
from app.services import gst_recon as recon
from app.services import gst_returns as svc

from .fy_param import active_company, fy_from_query
from .security import require_permission, tenant_context

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
KINDS = ("output", "input")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/v1/gst", tags=["gst"],
                   dependencies=[Depends(_no_store)])

Ctx = Annotated[SessionData, Depends(tenant_context)]
_read = require_permission(authz.REPORTS_READ)


class _Ports:
    def __init__(self, voucher_repo=Depends(get_voucher_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 party_repo=Depends(get_party_repo),
                 company_repo=Depends(get_company_repo),
                 stock_repo=Depends(get_stock_repo),
                 recon_repo=Depends(get_gst_recon_repo)):
        self.ports = svc.GstPorts(
            voucher_repo=voucher_repo, ledger_repo=ledger_repo,
            party_repo=party_repo, company_repo=company_repo,
            stock_repo=stock_repo)
        self.recon = recon.ReconPorts(
            recon_repo=recon_repo, voucher_repo=voucher_repo,
            ledger_repo=ledger_repo, party_repo=party_repo)


ITC_BASES = ("books", "reconciliation")


def _gstr3b(session: SessionData, deps_: _Ports, period: Optional[str],
            itc_basis: Optional[str]) -> dict:
    """C-C5 / D-C7: ITC as per books (default) or as per the latest ready
    reconciliation run for the period (409 when there is none)."""
    basis = (itc_basis or "books").strip().lower()
    if basis not in ITC_BASES:
        raise HTTPException(422, "itc_basis must be books or reconciliation")
    loaded = _load(session, deps_, period)
    if basis == "books":
        return svc.gstr3b(loaded)
    try:
        run, eligible = recon.eligible_for_3b(
            deps_.recon, loaded.company.id, loaded.period)
    except recon.ReconRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    return svc.gstr3b(loaded, itc=eligible, itc_run_id=run.id)


def jsonable(value):
    """Decimals → plain decimal strings (``"1234.50"``, rate ``"18"``), dates
    → ISO, UUIDs → str, recursively."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, uuid.UUID)):
        return value.isoformat() if isinstance(value, date) else str(value)
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def _load(session: SessionData, deps_: _Ports, period: Optional[str]):
    company_id = active_company(session)
    try:
        p = svc.parse_period(period)
    except svc.GstQueryError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        return svc.load(deps_.ports, company_id, p)
    except LookupError as exc:
        raise HTTPException(404, "Company not found") from exc


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(404, "Register not found")
    return kind


def _filters(party_ledger_id: Optional[str], gst_rate: Optional[str]) -> dict:
    try:
        return {"party_ledger_id": svc.parse_party_ledger_id(party_ledger_id),
                "gst_rate": svc.parse_gst_rate(gst_rate)}
    except svc.GstQueryError as exc:
        raise HTTPException(422, str(exc)) from exc


def _xlsx(data: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(data), media_type=_XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "Cache-Control": "private, no-store"})


@router.get("/periods")
def gst_periods(session: Ctx, _perm=Depends(_read),
                fy_repo=Depends(get_financial_year_repo),
                company_repo=Depends(get_company_repo),
                fy_id: Optional[str] = Query(None)):
    """C-C2: the FY's months or QRMP quarters, per the company setting."""
    company_id = active_company(session)
    fy = fy_from_query(fy_repo, company_id, fy_id)
    company = company_repo.get(company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    return jsonable(svc.periods(company, fy))


@router.get("/gstr1")
def gst_gstr1(session: Ctx, _perm=Depends(_read), deps_: _Ports = Depends(),
              period: Optional[str] = Query(None)):
    """C-C4: GSTR-1 sections from our sales and credit notes."""
    return jsonable(svc.gstr1(_load(session, deps_, period)))


@router.get("/gstr1.xlsx")
def gst_gstr1_xlsx(session: Ctx, _perm=Depends(_read),
                   deps_: _Ports = Depends(),
                   period: Optional[str] = Query(None)):
    """C-C8: one sheet per GSTR-1 section (offline-tool headers)."""
    return _xlsx(*svc.gstr1_xlsx(_load(session, deps_, period)))


@router.get("/gstr3b")
def gst_gstr3b(session: Ctx, _perm=Depends(_read), deps_: _Ports = Depends(),
               period: Optional[str] = Query(None),
               itc_basis: Optional[str] = Query(None)):
    """C-C5: the 3B summary with the 6.1 set-off. ``itc_basis`` (D-C7):
    ``books`` (default) or ``reconciliation`` (4A(5) = the latest ready run's
    eligible ITC; ``itc_run_id`` names it; 409 without a run)."""
    return jsonable(_gstr3b(session, deps_, period, itc_basis))


@router.get("/gstr3b.xlsx")
def gst_gstr3b_xlsx(session: Ctx, _perm=Depends(_read),
                    deps_: _Ports = Depends(),
                    period: Optional[str] = Query(None),
                    itc_basis: Optional[str] = Query(None)):
    loaded = _load(session, deps_, period)
    data = _gstr3b(session, deps_, period, itc_basis)
    return _xlsx(*svc.gstr3b_xlsx(loaded, data=data))


# The .xlsx route is declared before ``/registers/{kind}`` so ``output.xlsx``
# is never read as a register kind.
@router.get("/registers/{kind}.xlsx")
def gst_register_xlsx(kind: str, session: Ctx, _perm=Depends(_read),
                      deps_: _Ports = Depends(),
                      period: Optional[str] = Query(None),
                      party_ledger_id: Optional[str] = Query(None),
                      gst_rate: Optional[str] = Query(None)):
    kind = _kind(kind)
    filters = _filters(party_ledger_id, gst_rate)
    return _xlsx(*svc.register_xlsx(_load(session, deps_, period), kind,
                                    **filters))


@router.get("/registers/{kind}")
def gst_register(kind: str, session: Ctx, _perm=Depends(_read),
                 deps_: _Ports = Depends(),
                 period: Optional[str] = Query(None),
                 party_ledger_id: Optional[str] = Query(None),
                 gst_rate: Optional[str] = Query(None)):
    """C-C6: output (sales + credit notes) or input (purchases + debit notes)
    register, one row per (voucher, rate), notes negative."""
    kind = _kind(kind)
    filters = _filters(party_ledger_id, gst_rate)
    return jsonable(svc.register(_load(session, deps_, period), kind,
                                 **filters))


@router.get("/exceptions")
def gst_exceptions(session: Ctx, _perm=Depends(_read),
                   deps_: _Ports = Depends(),
                   period: Optional[str] = Query(None)):
    """C-C7: what the period's returns include with a caveat or leave out."""
    return jsonable(svc.exceptions(_load(session, deps_, period)))
