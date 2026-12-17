"""The active company's profile + books status (plan 0010 BE4, K1 + K2).

Tenant-scoped (``tenant_context``): the active company is the subject, so the
audit row and the posted-voucher check run under its RLS context. Reads need
``company:read``; edits ``org:manage`` (ADR-0028: no new permission). Every 4xx
``detail`` is a string (the body is taken as a raw object on purpose so an
unknown key is a curated 422, not a pydantic list).
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.deps import (get_audit_log_repo, get_company_repo,
                      get_document_repo, get_financial_year_repo,
                      get_platform_settings_repo, get_voucher_repo)
from app.ports.session_store import SessionData
from app.services import authz, storage_quota
from app.services import company as company_service

from .security import require_permission, tenant_context
from .serializers import company_dict

router = APIRouter(prefix="/api/v1", tags=["company"])

Ctx = Annotated[SessionData, Depends(tenant_context)]


def _active_company(session: SessionData, companies):
    if session.active_company_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Select a company first")
    c = companies.get(session.active_company_id)
    if c is None or c.org_id != session.active_org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return c


def company_profile_dict(c, *, has_posted_vouchers: bool) -> dict:
    """The K1 ``company`` object."""
    return {**company_dict(c), "has_posted_vouchers": has_posted_vouchers}


@router.get("/company")
def get_company(session: Ctx,
                _perm=Depends(require_permission(authz.COMPANY_READ)),
                companies=Depends(get_company_repo),
                fy_repo=Depends(get_financial_year_repo),
                voucher_repo=Depends(get_voucher_repo)):
    """K1: the active company plus its books status."""
    c = _active_company(session, companies)
    return {
        "company": company_profile_dict(
            c, has_posted_vouchers=voucher_repo.has_posted(c.id)),
        "books": company_service.books_status(
            fy_repo.list_for_company(c.id), date.today()),
    }


@router.patch("/company")
def patch_company(session: Ctx,
                  body: Dict[str, Any] = Body(...),
                  _perm=Depends(require_permission(authz.ORG_MANAGE)),
                  companies=Depends(get_company_repo),
                  voucher_repo=Depends(get_voucher_repo),
                  audit_repo=Depends(get_audit_log_repo)):
    """K2: edit the active company's profile. Audited as ``company.update``."""
    c = _active_company(session, companies)
    posted = voucher_repo.has_posted(c.id)
    try:
        updated = company_service.update_company(
            c, body, companies=companies, has_posted_vouchers=posted,
            audit_repo=audit_repo, actor_user_id=session.user_id)
    except company_service.CompanyInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except company_service.CompanyConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"company": company_profile_dict(updated, has_posted_vouchers=posted)}


@router.get("/company/storage")
def get_company_storage(
        session: Ctx,
        _perm=Depends(require_permission(authz.DOCUMENTS_READ)),
        companies=Depends(get_company_repo),
        docs=Depends(get_document_repo),
        settings=Depends(get_platform_settings_repo)):
    """Plan 0023 AC8: how much of its storage the active company uses
    (``limit_bytes`` / ``percent`` are null when unlimited)."""
    c = _active_company(session, companies)
    used, _ = docs.storage_usage(c.id)
    return storage_quota.company_view(
        c, storage_quota.read_settings(settings), used)
