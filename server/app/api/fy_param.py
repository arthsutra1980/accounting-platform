"""The ``fy_id`` / active-company resolution shared by the dated FY reads
(stock — plan 0012; reports — plan 0014 D6)."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import HTTPException

from app.ports.session_store import SessionData
from app.services import ledger_balances as lb
from app.services.fy_dates import today_ist


def active_company(session: SessionData) -> uuid.UUID:
    if session.active_company_id is None:
        raise HTTPException(400, "Select a company first")
    return session.active_company_id


def fy_from_query(fy_repo, company_id: uuid.UUID, fy_id: Optional[str]):
    """``fy_id`` given → that FY of the company; malformed or another
    company's → 404 (identical body). Omitted → the current FY; a company with
    none → 409."""
    fid = None
    if fy_id:
        try:
            fid = uuid.UUID(fy_id)
        except ValueError as exc:
            raise HTTPException(404, "Financial year not found") from exc
    try:
        return lb.resolve_fy(fy_repo, company_id, fid, today=today_ist())
    except lb.FinancialYearNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except lb.NoFinancialYear as exc:
        raise HTTPException(409, str(exc)) from exc
