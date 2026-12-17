"""Retention of stored originals — settings (plan 0021 BE4, AC3–AC6).

Company routes (``/company/retention``) are tenant-scoped like the rest of
``/company`` and read the active company; changing anything needs
``retention:manage`` from an **org-scoped** membership (``assert_org_permission``
with no active company, like ``companies:create``), so a per-company Owner or an
accountant is refused. Org routes address the org by id and move between its
companies' RLS contexts inside the one request transaction. Every 4xx
``detail`` is a string except the 409 ``confirm_lower`` object; bodies are raw
objects so each rule answers a curated 422.
"""
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.adapters.persistence.db import set_rls_context
from app.deps import (get_audit_log_repo, get_company_repo, get_db,
                      get_membership_repo, get_org_repo, get_retention_repo)
from app.ports.session_store import SessionData
from app.services import authz, retention_settings
from app.services.authz import permissions_for

from .company import _active_company
from .security import (assert_org_not_suspended, assert_org_permission,
                        get_current_session, require_permission,
                        tenant_context)

router = APIRouter(prefix="/api/v1", tags=["retention"])

Ctx = Annotated[SessionData, Depends(tenant_context)]
Session = Annotated[SessionData, Depends(get_current_session)]


def _can_edit(memberships, session: SessionData, org_id) -> bool:
    mems = memberships.list_for_user_in_org(session.user_id, org_id)
    return authz.RETENTION_MANAGE in permissions_for(mems, None)


def _require_manage(memberships, orgs, session: SessionData, org_id) -> None:
    assert_org_permission(memberships=memberships, orgs=orgs, session=session,
                          org_id=org_id, permission=authz.RETENTION_MANAGE)


def _input(exc: retention_settings.RetentionInputError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))


def _confirm(exc: retention_settings.ConfirmLower) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, {
        "code": "confirm_lower", "eligible_count": exc.eligible_count,
        "delete_not_before": exc.delete_not_before.isoformat(),
        "message": exc.message})


# --- company (AC3–AC5) -------------------------------------------------------
@router.get("/company/retention")
def get_company_retention(
        session: Ctx,
        _perm=Depends(require_permission(authz.COMPANY_READ)),
        companies=Depends(get_company_repo),
        memberships=Depends(get_membership_repo),
        retention=Depends(get_retention_repo)):
    """AC3: the company's effective retention and whether the caller may
    change it."""
    c = _active_company(session, companies)
    return retention_settings.company_view(
        retention, c.id, can_edit=_can_edit(memberships, session, c.org_id))


@router.post("/company/retention/preview")
def preview_company_retention(
        session: Ctx, body: Any = Body(...),
        companies=Depends(get_company_repo),
        memberships=Depends(get_membership_repo),
        orgs=Depends(get_org_repo),
        retention=Depends(get_retention_repo)):
    """AC4: what choosing ``years`` (null = the organization default) would do.
    Read-only."""
    c = _active_company(session, companies)
    _require_manage(memberships, orgs, session, c.org_id)
    try:
        years, _ = retention_settings.parse_body(
            body, allow_null=True, allow_confirm=False)
    except retention_settings.RetentionInputError as exc:
        raise _input(exc) from exc
    return retention_settings.preview_company(retention, c.id,
                                              years).as_dict()


@router.patch("/company/retention", responses={
    409: {"description": "Lowering makes originals eligible for deletion and "
                         "the count was not confirmed: ``detail`` is "
                         "``{code: confirm_lower, eligible_count, "
                         "delete_not_before, message}``"}})
def patch_company_retention(
        session: Ctx, body: Any = Body(...),
        companies=Depends(get_company_repo),
        memberships=Depends(get_membership_repo),
        orgs=Depends(get_org_repo),
        retention=Depends(get_retention_repo),
        audit_repo=Depends(get_audit_log_repo)):
    """AC5: set the company's own years (null = follow the organization)."""
    c = _active_company(session, companies)
    _require_manage(memberships, orgs, session, c.org_id)
    try:
        years, confirm = retention_settings.parse_body(
            body, allow_null=True, allow_confirm=True)
        retention_settings.update_company(
            retention, c.id, years, confirm, audit_repo=audit_repo,
            actor_user_id=session.user_id)
    except retention_settings.RetentionInputError as exc:
        raise _input(exc) from exc
    except retention_settings.ConfirmLower as exc:
        raise _confirm(exc) from exc
    return retention_settings.company_view(retention, c.id, can_edit=True)


# --- organization default (AC6) ----------------------------------------------
def _org(orgs, org_id: uuid.UUID):
    org = orgs.get(org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return org


@router.get("/orgs/{org_id}/retention")
def get_org_retention(org_id: uuid.UUID, session: Session,
                      memberships=Depends(get_membership_repo),
                      orgs=Depends(get_org_repo),
                      retention=Depends(get_retention_repo)):
    """AC6: the org default; any active member of the org may read it."""
    assert_org_not_suspended(orgs=orgs, org_id=org_id)
    mems = memberships.list_for_user_in_org(session.user_id, org_id)
    if not any(m.status == "active" for m in mems):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    org = _org(orgs, org_id)
    return retention_settings.org_view(
        retention, org_id, org.document_retention_years,
        can_edit=authz.RETENTION_MANAGE in permissions_for(mems, None))


@router.post("/orgs/{org_id}/retention/preview")
def preview_org_retention(org_id: uuid.UUID, session: Session,
                          body: Any = Body(...), db=Depends(get_db),
                          memberships=Depends(get_membership_repo),
                          orgs=Depends(get_org_repo),
                          retention=Depends(get_retention_repo)):
    """AC6 preview: ``eligible_count`` is summed over the companies that follow
    the organization default."""
    _require_manage(memberships, orgs, session, org_id)
    try:
        years, _ = retention_settings.parse_body(
            body, allow_null=False, allow_confirm=False)
    except retention_settings.RetentionInputError as exc:
        raise _input(exc) from exc
    org = _org(orgs, org_id)
    pv, _per = retention_settings.preview_org(
        retention, org_id, org.document_retention_years, years,
        lambda cid: set_rls_context(db, org_id, cid))
    return pv.as_dict()


@router.patch("/orgs/{org_id}/retention", responses={
    409: {"description": "``detail`` is ``{code: confirm_lower, "
                         "eligible_count, delete_not_before, message}``"}})
def patch_org_retention(org_id: uuid.UUID, session: Session,
                        body: Any = Body(...), db=Depends(get_db),
                        memberships=Depends(get_membership_repo),
                        orgs=Depends(get_org_repo),
                        companies=Depends(get_company_repo),
                        retention=Depends(get_retention_repo),
                        audit_repo=Depends(get_audit_log_repo)):
    """AC6: set the organization default; the companies that follow it are
    recomputed and one audit row is written per company of the org."""
    _require_manage(memberships, orgs, session, org_id)
    try:
        years, confirm = retention_settings.parse_body(
            body, allow_null=False, allow_confirm=True)
    except retention_settings.RetentionInputError as exc:
        raise _input(exc) from exc
    org = _org(orgs, org_id)
    try:
        retention_settings.update_org(
            retention, org_id, org.document_retention_years, years, confirm,
            company_ids=[c.id for c in companies.list_for_org(org_id)],
            enter=lambda cid: set_rls_context(db, org_id, cid),
            audit_repo=audit_repo, actor_user_id=session.user_id)
    except retention_settings.ConfirmLower as exc:
        raise _confirm(exc) from exc
    return retention_settings.org_view(
        retention, org_id, _org(orgs, org_id).document_retention_years,
        can_edit=True)
