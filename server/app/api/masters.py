"""Masters API — chart of accounts, parties, ledger statement (plan 0011).

Contract M1–M9 (``memory/plans/0011-masters.md``). Tenant-scoped
(``tenant_context``); reads need ``reports:read``, writes ``masters:write``.
Every 4xx ``detail`` is a string: bodies are taken as raw objects and query
values as strings so the service owns validation (unknown body key → 422,
non-string value → 422). An id of another company is 404 (the RLS-scoped repos
return nothing, and the service checks the company).
"""
from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Any, Optional

from fastapi import (APIRouter, Body, Depends, HTTPException, Query, Response,
                     status)

from app.deps import (get_account_group_repo, get_audit_log_repo,
                      get_financial_year_repo, get_ledger_entry_repo,
                      get_ledger_repo, get_party_repo)
from app.ports.session_store import SessionData
from app.domain import ledger_kind
from app.services import account_groups, authz
from app.services import ledger_balances as lb
from app.services import masters as masters_service
from app.services import trial_balance

from .security import require_permission, tenant_context
from .serializers import ledger_dict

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


# --- writes (masters:write) ---------------------------------------------------------
@contextmanager
def _write_errors():
    try:
        yield
    except masters_service.MastersInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except masters_service.MastersConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except masters_service.MastersNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/masters/account-groups", status_code=201)
def create_account_group(
        session: Ctx, body: Any = Body(None),
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        group_repo=Depends(get_account_group_repo),
        ledger_repo=Depends(get_ledger_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """G2: a sub-group under an existing group. Audited as
    ``account_group.create``."""
    company_id = _company(session)
    with _write_errors():
        row = account_groups.create_group(
            body, org_id=session.active_org_id, company_id=company_id,
            actor_user_id=session.user_id, groups=group_repo,
            ledgers=ledger_repo, audit_repo=audit_repo)
    return {"account_group": row}


@router.patch("/masters/account-groups/{group_id}")
def update_account_group(
        group_id: str, session: Ctx, body: Any = Body(None),
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        group_repo=Depends(get_account_group_repo),
        ledger_repo=Depends(get_ledger_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """G3: rename and/or move a user group. Audited as
    ``account_group.update``."""
    company_id = _company(session)
    gid = _uuid_or_404(group_id, "Account group")
    with _write_errors():
        row = account_groups.update_group(
            gid, body, company_id=company_id, actor_user_id=session.user_id,
            groups=group_repo, ledgers=ledger_repo, audit_repo=audit_repo)
    return {"account_group": row}


@router.delete("/masters/account-groups/{group_id}", status_code=204)
def delete_account_group(
        group_id: str, session: Ctx,
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        group_repo=Depends(get_account_group_repo),
        ledger_repo=Depends(get_ledger_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """G4: delete an empty user group. Audited as ``account_group.delete``."""
    company_id = _company(session)
    gid = _uuid_or_404(group_id, "Account group")
    with _write_errors():
        account_groups.delete_group(
            gid, company_id=company_id, actor_user_id=session.user_id,
            groups=group_repo, ledgers=ledger_repo, audit_repo=audit_repo)
    return Response(status_code=204)


@router.post("/masters/ledgers", status_code=201)
def create_masters_ledger(
        session: Ctx, body: Any = Body(None),
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """M3: create a ledger under any group. Audited as ``ledger.create``."""
    company_id = _company(session)
    with _write_errors():
        led, facts = masters_service.create_ledger(
            body, org_id=session.active_org_id, company_id=company_id,
            actor_user_id=session.user_id, ledgers=ledger_repo,
            groups=group_repo, parties=party_repo, audit_repo=audit_repo)
    return {"ledger": ledger_dict(led, facts)}


@router.patch("/masters/ledgers/{ledger_id}")
def update_masters_ledger(
        ledger_id: str, session: Ctx, body: Any = Body(None),
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """M4: rename and/or move a ledger. Audited as ``ledger.update``."""
    company_id = _company(session)
    lid = _uuid_or_404(ledger_id, "Ledger")
    with _write_errors():
        led, facts = masters_service.update_ledger(
            lid, body, company_id=company_id, actor_user_id=session.user_id,
            ledgers=ledger_repo, groups=group_repo, parties=party_repo,
            audit_repo=audit_repo)
    return {"ledger": ledger_dict(led, facts)}


@router.delete("/masters/ledgers/{ledger_id}", status_code=204)
def delete_masters_ledger(
        ledger_id: str, session: Ctx,
        _perm=Depends(require_permission(authz.MASTERS_WRITE)),
        ledger_repo=Depends(get_ledger_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """M8: delete an unused ledger. Audited as ``ledger.delete``."""
    company_id = _company(session)
    lid = _uuid_or_404(ledger_id, "Ledger")
    with _write_errors():
        masters_service.delete_ledger(
            lid, company_id=company_id, actor_user_id=session.user_id,
            ledgers=ledger_repo, audit_repo=audit_repo)
    return Response(status_code=204)


def _current_fy_or_none(fy_repo, company_id: uuid.UUID):
    """The FY a party row's balance is shown for after a write (the current
    one); none yet → the row shows 0."""
    try:
        return lb.resolve_fy(fy_repo, company_id, None)
    except lb.NoFinancialYear:
        return None


@router.post("/parties", status_code=201)
def create_party(session: Ctx, body: Any = Body(None),
                 _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                 fy_repo=Depends(get_financial_year_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 group_repo=Depends(get_account_group_repo),
                 party_repo=Depends(get_party_repo),
                 entry_repo=Depends(get_ledger_entry_repo),
                 audit_repo=Depends(get_audit_log_repo)):
    """M5: a customer or supplier + its ledger. Audited as ``party.create``."""
    company_id = _company(session)
    with _write_errors():
        row = masters_service.create_party(
            body, org_id=session.active_org_id, company_id=company_id,
            actor_user_id=session.user_id, ledgers=ledger_repo,
            groups=group_repo, parties=party_repo, entries=entry_repo,
            audit_repo=audit_repo,
            fy=_current_fy_or_none(fy_repo, company_id))
    return {"party": row}


@router.patch("/parties/{party_id}")
def update_party(party_id: str, session: Ctx, body: Any = Body(None),
                 _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                 fy_repo=Depends(get_financial_year_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 party_repo=Depends(get_party_repo),
                 entry_repo=Depends(get_ledger_entry_repo),
                 audit_repo=Depends(get_audit_log_repo)):
    """M6: edit a party (a rename renames its ledger). Audited as
    ``party.update``."""
    company_id = _company(session)
    pid = _uuid_or_404(party_id, "Party")
    with _write_errors():
        row = masters_service.update_party(
            pid, body, company_id=company_id, actor_user_id=session.user_id,
            ledgers=ledger_repo, parties=party_repo, entries=entry_repo,
            audit_repo=audit_repo,
            fy=_current_fy_or_none(fy_repo, company_id))
    return {"party": row}


@router.delete("/parties/{party_id}", status_code=204)
def delete_party(party_id: str, session: Ctx,
                 _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                 ledger_repo=Depends(get_ledger_repo),
                 party_repo=Depends(get_party_repo),
                 audit_repo=Depends(get_audit_log_repo)):
    """M9: delete an unused party and its ledger. Audited as
    ``party.delete``."""
    company_id = _company(session)
    pid = _uuid_or_404(party_id, "Party")
    with _write_errors():
        masters_service.delete_party(
            pid, company_id=company_id, actor_user_id=session.user_id,
            ledgers=ledger_repo, parties=party_repo, audit_repo=audit_repo)
    return Response(status_code=204)


# --- M7 statement ----------------------------------------------------------------------
_ISO_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _query_date(value: Optional[str], field: str) -> Optional[date]:
    if value is None or value == "":
        return None
    try:
        if not _ISO_DATE.match(value):
            raise ValueError(value)
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{field} must be a date (YYYY-MM-DD)") from exc


@router.get("/ledgers/{ledger_id}/statement")
def get_ledger_statement(
        ledger_id: str, session: Ctx,
        _perm=Depends(require_permission(authz.REPORTS_READ)),
        fy_repo=Depends(get_financial_year_repo),
        ledger_repo=Depends(get_ledger_repo),
        group_repo=Depends(get_account_group_repo),
        party_repo=Depends(get_party_repo),
        entry_repo=Depends(get_ledger_entry_repo),
        fy_id: Optional[str] = Query(None),
        from_: Optional[str] = Query(None, alias="from"),
        to: Optional[str] = Query(None)):
    """M7: one ledger's statement for a FY / date range — opening row,
    rows with running balance + particulars, totals and closing."""
    company_id = _company(session)
    lid = _uuid_or_404(ledger_id, "Ledger")
    with _write_errors():
        led = masters_service.company_ledger(ledger_repo, company_id, lid)
    fy = _fy(fy_repo, company_id, fy_id)
    start, end = _query_date(from_, "from"), _query_date(to, "to")
    try:
        body = trial_balance.ledger_statement(
            entry_repo=entry_repo, ledger_id=led.id, fy=fy, date_from=start,
            date_to=end)
    except trial_balance.StatementInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    groups = ledger_kind.by_id(group_repo.list_for_company(company_id))
    party = party_repo.get(led.party_id) if led.party_id else None
    facts = ledger_kind.ledger_facts(led, groups,
                                     {party.id: party} if party else {})
    return {"statement": {
        "ledger": {"id": str(led.id), "name": led.name,
                   "group_name": facts["group_name"],
                   "nature": facts["nature"], "kind": facts["kind"]},
        **body}}
