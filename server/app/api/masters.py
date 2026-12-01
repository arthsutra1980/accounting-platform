"""Masters API — chart of accounts, parties, ledger statement (plan 0011).

Contract M1–M9 (``memory/plans/0011-masters.md``). Tenant-scoped
(``tenant_context``); reads need ``reports:read``, writes ``masters:write``.
Every 4xx ``detail`` is a string: bodies are taken as raw objects and query
values as strings so the service owns validation (unknown body key → 422,
non-string value → 422). An id of another company is 404 (the RLS-scoped repos
return nothing, and the service checks the company).
"""
from __future__ import annotations

import uuid
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.deps import (get_account_group_repo, get_financial_year_repo,
                      get_ledger_entry_repo, get_ledger_repo, get_party_repo)
from app.ports.session_store import SessionData
from app.services import authz
from app.services import ledger_balances as lb
from app.services import masters as masters_service

from .security import require_permission, tenant_context

router = APIRouter(prefix="/api/v1", tags=["masters"])

Ctx = Annotated[SessionData, Depends(tenant_context)]


def _company(session: SessionData) -> uuid.UUID:
    if session.active_company_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Select a company first")
    return session.active_company_id


def _uuid_or_404(value: Optional[str], what: str) -> Optional[uuid.UUID]:
    """A malformed id can't name one of this company's rows → 404."""
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found") from exc


def _fy(fy_repo, company_id: uuid.UUID, fy_id: Optional[str]):
    try:
        return lb.resolve_fy(fy_repo, company_id,
                             _uuid_or_404(fy_id, "Financial year"))
    except lb.FinancialYearNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except lb.NoFinancialYear as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


# --- M1 / M2 reads -------------------------------------------------------------------
@router.get("/chart-of-accounts")
def get_chart_of_accounts(
        session: Ctx,
        _perm=Depends(require_permission(authz.REPORTS_READ)),
        fy_repo=Depends(get_financial_year_repo),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        entry_repo=Depends(get_ledger_entry_repo),
        fy_id: Optional[str] = Query(None)):
    """M1: every ledger with its FY opening/closing net and edit flags."""
    company_id = _company(session)
    fy = _fy(fy_repo, company_id, fy_id)
    return {"chart": masters_service.chart_of_accounts(
        company_id=company_id, fy=fy, ledgers=ledger_repo, groups=group_repo,
        parties=party_repo, entries=entry_repo)}


@router.get("/parties")
def get_parties(session: Ctx,
                _perm=Depends(require_permission(authz.REPORTS_READ)),
                fy_repo=Depends(get_financial_year_repo),
                ledger_repo=Depends(get_ledger_repo),
                party_repo=Depends(get_party_repo),
                entry_repo=Depends(get_ledger_entry_repo),
                fy_id: Optional[str] = Query(None)):
    """M2: customers and suppliers with their FY closing balance + position."""
    company_id = _company(session)
    fy = _fy(fy_repo, company_id, fy_id)
    return {"parties": masters_service.party_lists(
        company_id=company_id, fy=fy, ledgers=ledger_repo, parties=party_repo,
        entries=entry_repo)}
