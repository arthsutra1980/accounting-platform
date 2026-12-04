"""Stock API — items master, opening stock, movements (plan 0012 S1–S4, S6, S7).

Tenant-scoped (``tenant_context``). Reads need ``reports:read``; item create ``stock:write``
(plan 0012b), edit/delete ``masters:write``; opening stock ``periods:manage``. Bodies are taken raw so the
service owns validation (every 4xx ``detail`` is a string; unknown keys → 422).
Another company's id is 404.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from app.deps import (get_account_group_repo, get_audit_log_repo,
                      get_company_repo, get_financial_period_repo,
                      get_financial_year_repo, get_ledger_entry_repo,
                      get_ledger_repo, get_numbering_repo, get_party_repo,
                      get_stock_group_repo, get_stock_mapping_repo,
                      get_stock_repo,
                      get_voucher_repo, get_voucher_type_repo)
from app.ports.session_store import SessionData
from app.services import authz, corrections, fy_close, opening_balances, posting
from app.services import ledger_balances as lb
from app.services import stock_groups as sg
from app.services import stock_items as si
from app.services import stock_valuation as sv
from app.services import vouchers

from .fy_param import active_company as _company
from .fy_param import fy_from_query as _fy
from .security import require_permission, tenant_context

router = APIRouter(prefix="/api/v1", tags=["stock"])

Ctx = Annotated[SessionData, Depends(tenant_context)]


@contextmanager
def _errors():
    try:
        yield
    except (si.StockInputError, sv.StockQueryError,
            opening_balances.OpeningInputError,
            vouchers.VoucherValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (si.StockNotFound, lb.FinancialYearNotFound,
            fy_close.FinancialYearNotFound) as exc:
        raise HTTPException(404, str(exc)) from exc
    except (si.StockConflict, lb.NoFinancialYear,
            opening_balances.OpeningNotEditable,
            corrections.CorrectionError, posting.PostingError) as exc:
        raise HTTPException(409, str(exc)) from exc


# --- S1 / S2 / S3 / S4 ---------------------------------------------------------
@router.get("/stock-items")
def list_stock_items(session: Ctx,
                     _perm=Depends(require_permission(authz.REPORTS_READ)),
                     fy_repo=Depends(get_financial_year_repo),
                     stock_repo=Depends(get_stock_repo),
                     group_repo=Depends(get_stock_group_repo),
                     fy_id: Optional[str] = Query(None),
                     as_of: Optional[str] = Query(None),
                     group_id: Optional[str] = Query(None)):
    """S1: every item with its FY figures as at ``as_of``. ``group_id`` limits
    the items (and totals) to that group and its descendants."""
    company_id = _company(session)
    fy = _fy(fy_repo, company_id, fy_id)
    with _errors():
        day = sv.resolve_as_of(fy, as_of)
        wanted = (sg.subtree(group_repo, company_id, group_id)
                  if group_id else None)
        return {"stock": sv.stock_report(stock_repo, company_id, fy, day,
                                         group_ids=wanted)}


def _item_out(stock_repo, fy_repo, company_id, item) -> dict:
    """An S1 item at the S1 default as_of (current FY, today clamped)."""
    try:
        fy = lb.resolve_fy(fy_repo, company_id, None, today=sv.today_ist())
    except lb.NoFinancialYear:
        return sv.item_dict(item, None, used=False)
    return sv.one_item(stock_repo, item, fy, sv.resolve_as_of(fy, None))


@router.post("/stock-items", status_code=201)
def create_stock_item(session: Ctx, body: Any = Body(None),
                      _perm=Depends(require_permission(authz.STOCK_WRITE)),
                      stock_repo=Depends(get_stock_repo),
                      company_repo=Depends(get_company_repo),
                      group_repo=Depends(get_stock_group_repo),
                      fy_repo=Depends(get_financial_year_repo),
                      audit_repo=Depends(get_audit_log_repo)):
    """S2: create an item (audited ``stock_item.create``)."""
    company_id = _company(session)
    with _errors():
        item = si.create_item(
            stock_repo=stock_repo, company_repo=company_repo,
            org_id=session.active_org_id, company_id=company_id, body=body,
            actor_user_id=session.user_id, audit_repo=audit_repo,
            group_repo=group_repo)
    return {"item": _item_out(stock_repo, fy_repo, company_id, item)}


@router.patch("/stock-items/{item_id}")
def update_stock_item(item_id: str, session: Ctx, body: Any = Body(None),
                      _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                      stock_repo=Depends(get_stock_repo),
                      group_repo=Depends(get_stock_group_repo),
                      fy_repo=Depends(get_financial_year_repo),
                      audit_repo=Depends(get_audit_log_repo)):
    """S3: changed keys only; unit only while unused; no-op → no audit."""
    company_id = _company(session)
    with _errors():
        item = si.update_item(
            stock_repo=stock_repo, company_id=company_id, item_id=item_id,
            body=body, actor_user_id=session.user_id, audit_repo=audit_repo,
            group_repo=group_repo)
    return {"item": _item_out(stock_repo, fy_repo, company_id, item)}


@router.delete("/stock-items/{item_id}", status_code=204)
def delete_stock_item(item_id: str, session: Ctx,
                      _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                      stock_repo=Depends(get_stock_repo),
                      mapping_repo=Depends(get_stock_mapping_repo),
                      audit_repo=Depends(get_audit_log_repo)):
    """S4: delete while unused (its mappings go with it, one audit row)."""
    company_id = _company(session)
    with _errors():
        si.delete_item(stock_repo=stock_repo, company_id=company_id,
                       item_id=item_id, actor_user_id=session.user_id,
                       audit_repo=audit_repo, mapping_repo=mapping_repo)
    return Response(status_code=204)


# --- stock groups SG1 / SG2 / SG3 / SG4 ----------------------------------------
@router.get("/stock-groups")
def list_stock_groups(session: Ctx,
                      _perm=Depends(require_permission(authz.REPORTS_READ)),
                      group_repo=Depends(get_stock_group_repo)):
    """SG1: every stock group with its direct item / sub-group counts."""
    return {"stock_groups": sg.group_rows(_company(session), group_repo)}


@router.post("/stock-groups", status_code=201)
def create_stock_group(session: Ctx, body: Any = Body(None),
                       _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                       group_repo=Depends(get_stock_group_repo),
                       company_repo=Depends(get_company_repo),
                       audit_repo=Depends(get_audit_log_repo)):
    """SG2: create a group (audited ``stock_group.create``)."""
    company_id = _company(session)
    with _errors():
        row = sg.create_group(
            body, org_id=session.active_org_id, company_id=company_id,
            actor_user_id=session.user_id, groups=group_repo,
            company_repo=company_repo, audit_repo=audit_repo)
    return {"stock_group": row}


@router.patch("/stock-groups/{group_id}")
def update_stock_group(group_id: str, session: Ctx, body: Any = Body(None),
                       _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                       group_repo=Depends(get_stock_group_repo),
                       audit_repo=Depends(get_audit_log_repo)):
    """SG3: changed keys only; existing items are never touched."""
    company_id = _company(session)
    with _errors():
        row = sg.update_group(
            group_id, body, company_id=company_id,
            actor_user_id=session.user_id, groups=group_repo,
            audit_repo=audit_repo)
    return {"stock_group": row}


@router.delete("/stock-groups/{group_id}", status_code=204)
def delete_stock_group(group_id: str, session: Ctx,
                       _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                       group_repo=Depends(get_stock_group_repo),
                       audit_repo=Depends(get_audit_log_repo)):
    """SG4: delete an empty group (audited ``stock_group.delete``)."""
    company_id = _company(session)
    with _errors():
        sg.delete_group(group_id, company_id=company_id,
                        actor_user_id=session.user_id, groups=group_repo,
                        audit_repo=audit_repo)
    return Response(status_code=204)


# --- S7 ------------------------------------------------------------------------
@router.get("/stock-items/{item_id}/movements")
def stock_item_movements(item_id: str, session: Ctx,
                         _perm=Depends(require_permission(authz.REPORTS_READ)),
                         fy_repo=Depends(get_financial_year_repo),
                         stock_repo=Depends(get_stock_repo),
                         fy_id: Optional[str] = Query(None),
                         date_from: Optional[str] = Query(None, alias="from"),
                         date_to: Optional[str] = Query(None, alias="to")):
    """S7: one item's movements in a FY date range."""
    company_id = _company(session)
    with _errors():
        item = si.company_item(stock_repo, company_id, item_id)
    fy = _fy(fy_repo, company_id, fy_id)
    with _errors():
        return {"movements": sv.stock_movements(
            stock_repo, item, fy, date_from=date_from, date_to=date_to)}


# --- S6 ------------------------------------------------------------------------
class _OpeningDeps:
    def __init__(self, voucher_repo=Depends(get_voucher_repo),
                 numbering_repo=Depends(get_numbering_repo),
                 entry_repo=Depends(get_ledger_entry_repo),
                 voucher_type_repo=Depends(get_voucher_type_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 fy_repo=Depends(get_financial_year_repo),
                 period_repo=Depends(get_financial_period_repo),
                 group_repo=Depends(get_account_group_repo),
                 party_repo=Depends(get_party_repo),
                 stock_repo=Depends(get_stock_repo)):
        self.stock = stock_repo
        self.ports = opening_balances.OpeningPorts(
            posting=corrections.PostingPorts(
                voucher_repo=voucher_repo, numbering_repo=numbering_repo,
                entry_repo=entry_repo, voucher_type_repo=voucher_type_repo,
                ledger_repo=ledger_repo, financial_year_repo=fy_repo,
                period_repo=period_repo, stock_repo=stock_repo),
            groups=group_repo, parties=party_repo)


@router.get("/stock/opening")
def get_opening_stock(session: Ctx,
                      _perm=Depends(require_permission(authz.REPORTS_READ)),
                      deps_: _OpeningDeps = Depends()):
    """S6 GET: the earliest FY's opening stock."""
    company_id = _company(session)
    with _errors():
        return {"opening_stock": si.get_opening_stock(
            deps_.ports, deps_.stock, company_id)}


@router.put("/stock/opening")
def put_opening_stock(session: Ctx, body: Any = Body(None),
                      _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                      deps_: _OpeningDeps = Depends(),
                      audit_repo=Depends(get_audit_log_repo)):
    """S6 PUT: replace the full opening-stock set (one opening re-post)."""
    company_id = _company(session)
    with _errors():
        return {"opening_stock": si.set_opening_stock(
            deps_.ports, deps_.stock, company_id, body,
            actor_user_id=session.user_id, audit_repo=audit_repo)}
