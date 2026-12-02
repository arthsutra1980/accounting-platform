"""Stock item mappings + create-item-from-line (plan 0012b T3–T6).

A mapping resolves an invoice-line description to a stock item (or "not a stock
item"), company-wide or for one party. Bodies are taken raw so the service owns
validation (every 4xx ``detail`` is a string; unknown keys → 422). Another
company's id is 404. ``stock:write`` adds a mapping only for a line that
currently needs an item; changing/deleting one needs ``masters:write``.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from app.deps import (get_audit_log_repo, get_company_repo, get_document_repo,
                      get_financial_year_repo, get_party_repo,
                      get_stock_mapping_repo, get_stock_repo, get_user_repo)
from app.domain import document_status
from app.ports.session_store import SessionData
from app.services import authz
from app.services import stock_inbox as inbox
from app.services import stock_items as si

from .security import get_permissions, require_permission, tenant_context
from .serializers import _shown_invoices
from .stock import _item_out

router = APIRouter(prefix="/api/v1", tags=["stock"])

Ctx = Annotated[SessionData, Depends(tenant_context)]


def _company(session: SessionData) -> uuid.UUID:
    if session.active_company_id is None:
        raise HTTPException(400, "Select a company first")
    return session.active_company_id


@contextmanager
def _errors():
    try:
        yield
    except inbox.StockInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except inbox.StockNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except inbox.StockConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except inbox.MappingForbidden as exc:
        raise HTTPException(403, str(exc)) from exc


@router.put("/stock-mappings")
def put_stock_mapping(session: Ctx, body: Any = Body(None),
                      _perm=Depends(require_permission(authz.STOCK_WRITE)),
                      perms=Depends(get_permissions),
                      company_repo=Depends(get_company_repo),
                      stock_repo=Depends(get_stock_repo),
                      party_repo=Depends(get_party_repo),
                      document_repo=Depends(get_document_repo),
                      mapping_repo=Depends(get_stock_mapping_repo),
                      user_repo=Depends(get_user_repo),
                      audit_repo=Depends(get_audit_log_repo)):
    """T3: set the mapping for ``description`` (+ optional party). A clerk may
    only add one for a line that currently needs an item."""
    company_id = _company(session)
    with _errors():
        row, replaced = inbox.set_mapping(
            body=body, perms=perms, org_id=session.active_org_id,
            company_id=company_id, actor_user_id=session.user_id,
            stock_repo=stock_repo, party_repo=party_repo,
            document_repo=document_repo, mapping_repo=mapping_repo,
            audit_repo=audit_repo, user_repo=user_repo,
            ctx_loader=lambda: inbox.load_context(
                company_repo=company_repo, stock_repo=stock_repo,
                mapping_repo=mapping_repo, party_repo=party_repo,
                company_id=company_id))
    return {"mapping": row, "replaced": replaced}


@router.delete("/stock-mappings/{mapping_id}", status_code=204)
def delete_stock_mapping(mapping_id: str, session: Ctx,
                         _perm=Depends(require_permission(authz.MASTERS_WRITE)),
                         mapping_repo=Depends(get_stock_mapping_repo),
                         audit_repo=Depends(get_audit_log_repo)):
    """T4: forget a mapping."""
    company_id = _company(session)
    with _errors():
        inbox.delete_mapping(
            mapping_id=mapping_id, company_id=company_id,
            actor_user_id=session.user_id, mapping_repo=mapping_repo,
            audit_repo=audit_repo)
    return Response(status_code=204)


@router.get("/stock-mappings")
def list_stock_mappings(session: Ctx,
                        _perm=Depends(require_permission(authz.REPORTS_READ)),
                        mapping_repo=Depends(get_stock_mapping_repo),
                        party_repo=Depends(get_party_repo),
                        stock_repo=Depends(get_stock_repo),
                        user_repo=Depends(get_user_repo),
                        stock_item_id: Optional[str] = Query(None),
                        not_stock: bool = Query(False),
                        party_id: Optional[str] = Query(None)):
    """T5: the company's mappings (optionally filtered)."""
    company_id = _company(session)
    with _errors():
        return {"mappings": inbox.list_mappings(
            mapping_repo=mapping_repo, party_repo=party_repo,
            stock_repo=stock_repo, user_repo=user_repo, company_id=company_id,
            stock_item_id=stock_item_id, not_stock=not_stock,
            party_id=party_id)}


@router.post("/documents/{document_id}/invoices/{invoice_index}"
             "/items/{line_index}/stock-item", status_code=201)
def create_item_from_line(document_id: str, invoice_index: str,
                          line_index: str, session: Ctx,
                          body: Any = Body(None),
                          _perm=Depends(require_permission(authz.STOCK_WRITE)),
                          perms=Depends(get_permissions),
                          docs=Depends(get_document_repo),
                          company_repo=Depends(get_company_repo),
                          stock_repo=Depends(get_stock_repo),
                          party_repo=Depends(get_party_repo),
                          mapping_repo=Depends(get_stock_mapping_repo),
                          fy_repo=Depends(get_financial_year_repo),
                          user_repo=Depends(get_user_repo),
                          audit_repo=Depends(get_audit_log_repo)):
    """T6: create an item from one reading line and map the line's description
    to it (company-wide or for the invoice's party), in one transaction."""
    company_id = _company(session)
    with _errors():
        d = inbox._company_document(docs, company_id, document_id)
        if d.kind != "invoice":
            raise inbox.StockInputError(
                f"a {d.kind!r} document is not reviewed for bridging")
        try:
            if d.discarded_at is not None:
                raise document_status.InvalidTransition(
                    "a discarded document cannot be reviewed")
            document_status.after_review(d.status)
        except document_status.InvalidTransition as exc:
            raise inbox.StockConflict(str(exc)) from exc
        ctx = inbox.load_context(
            company_repo=company_repo, stock_repo=stock_repo,
            mapping_repo=mapping_repo, party_repo=party_repo,
            company_id=company_id)
        item, mapping = inbox.create_item_from_line(
            document=d, invoice_index=invoice_index, line_index=line_index,
            body=body, perms=perms, org_id=session.active_org_id,
            company_id=company_id, actor_user_id=session.user_id,
            shown_invoices=_shown_invoices(d), ctx=ctx, stock_repo=stock_repo,
            company_repo=company_repo, mapping_repo=mapping_repo,
            audit_repo=audit_repo)
    row = inbox.mapping_rows(
        [mapping], party_repo=party_repo, stock_repo=stock_repo,
        user_repo=user_repo, company_id=company_id)[0]
    return {"item": _item_out(stock_repo, fy_repo, company_id, item),
            "mapping": row}
