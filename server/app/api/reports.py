"""Reports API — Day Book, Profit & Loss, Balance Sheet (plan 0014, R1–R3).

Read-only and tenant-scoped (``tenant_context``); all three need
``reports:read`` and answer ``Cache-Control: private, no-store``. The figures
come from ``app.services.reports``; this module only resolves the FY, applies
the query limits and serializes.

The Day Book search text ``q`` is never logged or echoed in an error, which is
why its length is checked here: a pydantic constraint would send the rejected
value back in the 422 body.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.deps import (get_account_group_repo, get_company_repo,
                      get_financial_year_repo, get_ledger_entry_repo,
                      get_ledger_repo, get_stock_repo)
from app.domain.reports import ReportIntegrityError
from app.ports.session_store import SessionData
from app.services import authz, reports
from app.services.fy_dates import QueryInputError

from .fy_param import active_company, fy_from_query
from .security import require_permission, tenant_context
from .serializers import (balance_sheet_dict, day_book_dict,
                          profit_and_loss_dict)

_log = logging.getLogger(__name__)

Q_MAX = 100
Q_TOO_LONG = f"q must be at most {Q_MAX} characters"
BROKEN_BOOKS = ("This report can't be produced because the books don't "
                "balance. Please contact support.")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/v1/reports", tags=["reports"],
                   dependencies=[Depends(_no_store)])

Ctx = Annotated[SessionData, Depends(tenant_context)]
_read = require_permission(authz.REPORTS_READ)


class _Ports:
    def __init__(self, entry_repo=Depends(get_ledger_entry_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 group_repo=Depends(get_account_group_repo),
                 stock_repo=Depends(get_stock_repo),
                 company_repo=Depends(get_company_repo)):
        self.ports = reports.ReportPorts(
            entry_repo=entry_repo, ledger_repo=ledger_repo,
            group_repo=group_repo, stock_repo=stock_repo,
            company_repo=company_repo)


@contextmanager
def _errors(company_id):
    try:
        yield
    except QueryInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ReportIntegrityError as exc:
        # the company id only: no figures, names or search text
        _log.error("report integrity error for company %s", company_id)
        raise HTTPException(500, BROKEN_BOOKS) from exc


@router.get("/day-book")
def day_book(session: Ctx, _perm=Depends(_read),
             fy_repo=Depends(get_financial_year_repo),
             entry_repo=Depends(get_ledger_entry_repo),
             fy_id: Optional[str] = Query(None),
             date_from: Optional[str] = Query(None, alias="from"),
             date_to: Optional[str] = Query(None, alias="to"),
             q: Optional[str] = Query(None),
             include_cancelled: bool = Query(True),
             page: int = Query(1, ge=1),
             page_size: int = Query(reports.DEFAULT_PAGE_SIZE, ge=1,
                                    le=reports.MAX_PAGE_SIZE)):
    """R1: one page of the vouchers in a date range, with the server total."""
    company_id = active_company(session)
    if q is not None and len(q) > Q_MAX:
        raise HTTPException(422, Q_TOO_LONG)
    fy = fy_from_query(fy_repo, company_id, fy_id)
    with _errors(company_id):
        book = reports.day_book(
            entry_repo=entry_repo, fy=fy, date_from=date_from,
            date_to=date_to, q=q, include_cancelled=include_cancelled,
            page=page, page_size=page_size)
    return {"day_book": day_book_dict(book)}


@router.get("/profit-and-loss")
def profit_and_loss(session: Ctx, _perm=Depends(_read),
                    fy_repo=Depends(get_financial_year_repo),
                    deps_: _Ports = Depends(),
                    fy_id: Optional[str] = Query(None),
                    date_from: Optional[str] = Query(None, alias="from"),
                    date_to: Optional[str] = Query(None, alias="to")):
    """R2: profit and loss for a date range inside one FY."""
    company_id = active_company(session)
    fy = fy_from_query(fy_repo, company_id, fy_id)
    with _errors(company_id):
        report = reports.profit_and_loss(
            ports=deps_.ports, company_id=company_id, fy=fy,
            date_from=date_from, date_to=date_to)
    return {"profit_and_loss": profit_and_loss_dict(report)}


@router.get("/balance-sheet")
def balance_sheet(session: Ctx, _perm=Depends(_read),
                  fy_repo=Depends(get_financial_year_repo),
                  deps_: _Ports = Depends(),
                  fy_id: Optional[str] = Query(None),
                  as_of: Optional[str] = Query(None)):
    """R3: the balance sheet as at a date."""
    company_id = active_company(session)
    fy = fy_from_query(fy_repo, company_id, fy_id)
    with _errors(company_id):
        report = reports.balance_sheet(
            ports=deps_.ports, company_id=company_id, fy=fy, as_of=as_of)
    return {"balance_sheet": balance_sheet_dict(report)}
