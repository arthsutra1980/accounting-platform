"""GST purchase reconciliation API (plan 0018 D4, contract D-C6).

Routes under ``/api/v1/gst/recon``, active company only (RLS). Reading runs
needs ``reports:read``; creating a run and recording actions need
``vouchers:write`` (the people who fix the books). Uploads go through the same
checks as every other upload (size, sniffed type, xlsx archive guard). Errors
are string ``detail``s: 422 bad input, 404 not in the company, 409 refused,
503 storage unavailable (nothing saved).
"""
from __future__ import annotations

import io
import logging
from typing import Annotated, Optional

from fastapi import (APIRouter, Body, Depends, File, Form, HTTPException,
                     Query, Response, UploadFile, status)
from fastapi.responses import JSONResponse, StreamingResponse

from app.deps import (get_audit_log_repo, get_blob_storage,
                      get_gst_recon_repo, get_ledger_repo, get_on_rollback,
                      get_party_repo, get_settings, get_voucher_repo)
from app.domain import upload_types
from app.ports.blob_storage import BlobStorage, BlobStorageError
from app.ports.session_store import SessionData
from app.services import authz
from app.services import gst_recon as svc
from app.settings import Settings

from .documents import _read_uploads
from .fy_param import active_company
from .gst import jsonable
from .security import require_permission, tenant_context

_log = logging.getLogger(__name__)
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_FILENAME_MAX = 512


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/v1/gst/recon", tags=["gst-recon"],
                   dependencies=[Depends(_no_store)])

Ctx = Annotated[SessionData, Depends(tenant_context)]
_read = require_permission(authz.REPORTS_READ)
_write = require_permission(authz.VOUCHERS_WRITE)


class _Ports:
    def __init__(self, recon_repo=Depends(get_gst_recon_repo),
                 voucher_repo=Depends(get_voucher_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 party_repo=Depends(get_party_repo),
                 audit_repo=Depends(get_audit_log_repo)):
        self.ports = svc.ReconPorts(
            recon_repo=recon_repo, voucher_repo=voucher_repo,
            ledger_repo=ledger_repo, party_repo=party_repo,
            audit_repo=audit_repo)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.ReconInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except svc.ReconNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except svc.ReconRefused as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(session: Ctx, _perm=Depends(_write), deps_: _Ports = Depends(),
               blobs: BlobStorage = Depends(get_blob_storage),
               on_rollback=Depends(get_on_rollback),
               settings: Settings = Depends(get_settings),
               file: UploadFile = File(...),
               period: Optional[str] = Form(None),
               source_kind: Optional[str] = Form(None),
               tolerance: Optional[str] = Form(None),
               date_window_days: Optional[str] = Form(None)):
    """Upload a portal file for a period: store, read, match and save one run
    (one transaction). 422 when nothing can be read — nothing is saved."""
    company_id = active_company(session)
    [upload] = _read_uploads([file], (upload_types.XLSX,), settings)
    try:
        run = _call(svc.create_run, deps_.ports, blobs,
                    on_rollback=on_rollback, org_id=session.active_org_id,
                    company_id=company_id, user_id=session.user_id,
                    period_key=period, source_kind=source_kind,
                    file_name=(upload.filename or "portal.xlsx")[
                        :_FILENAME_MAX],
                    data=upload.data, tolerance=tolerance,
                    date_window_days=date_window_days)
    except BlobStorageError as exc:
        _log.error("could not store a reconciliation file", exc_info=True)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Could not store the uploaded file; nothing was "
                            "saved") from exc
    return JSONResponse({"run": jsonable(svc.run_dict(run))},
                        status_code=status.HTTP_201_CREATED,
                        headers={"Cache-Control": "private, no-store"})


@router.get("/runs")
def list_runs(session: Ctx, _perm=Depends(_read), deps_: _Ports = Depends(),
              period: Optional[str] = Query(None)):
    """Runs of the company (optionally one period), newest first."""
    company_id = active_company(session)
    return jsonable(_call(svc.list_runs, deps_.ports, company_id, period))


# Declared before ``/runs/{run_id}`` so ``<id>.xlsx`` is never read as an id.
@router.get("/runs/{run_id}.xlsx")
def run_xlsx(run_id: str, session: Ctx, _perm=Depends(_read),
             deps_: _Ports = Depends()):
    """Results export, one sheet per outcome."""
    active_company(session)
    data, filename = _call(svc.xlsx, deps_.ports, run_id)
    return StreamingResponse(
        io.BytesIO(data), media_type=_XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "Cache-Control": "private, no-store"})


@router.get("/runs/{run_id}")
def run_detail(run_id: str, session: Ctx, _perm=Depends(_read),
               deps_: _Ports = Depends(),
               outcome: Optional[str] = Query(None),
               flag: Optional[str] = Query(None),
               q: Optional[str] = Query(None),
               page: Optional[str] = Query(None),
               page_size: Optional[str] = Query(None)):
    """``{run, summary, results: {items, total}}`` (D-C6, D-C7)."""
    active_company(session)
    return jsonable(_call(svc.detail, deps_.ports, run_id, outcome=outcome,
                          flag=flag, q=q, page=page, page_size=page_size))


@router.post("/runs/{run_id}/results/{result_id}/actions",
             status_code=status.HTTP_201_CREATED)
def record_action(run_id: str, result_id: str, session: Ctx,
                  _perm=Depends(_write), deps_: _Ports = Depends(),
                  body: dict = Body(...)):
    """Append an action: ``{action, note?, voucher_id?}``. Wrong action for
    the outcome → 409."""
    company_id = active_company(session)
    if not isinstance(body, dict):
        raise HTTPException(422, "Body must be a JSON object")
    note = body.get("note")
    voucher_id = body.get("voucher_id")
    action = body.get("action")
    for name, value in (("action", action), ("note", note),
                        ("voucher_id", voucher_id)):
        if value is not None and not isinstance(value, str):
            raise HTTPException(422, f"{name} must be a string")
    out = _call(svc.record_action, deps_.ports, run_id, result_id,
                org_id=session.active_org_id, company_id=company_id,
                user_id=session.user_id, action=action, note=note,
                voucher_id=voucher_id)
    return JSONResponse(jsonable(out), status_code=status.HTTP_201_CREATED,
                        headers={"Cache-Control": "private, no-store"})
