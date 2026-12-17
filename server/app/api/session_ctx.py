"""Active-context switching: org-switcher + company-switcher (B3.6).

The session carries ``active_org`` + ``active_company`` (ADR-0017); these
endpoints move them, validating membership first so a user can never switch into
an org/company they have no access to. RLS context on the next request derives
from the updated session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import (get_company_repo, get_membership_repo, get_org_repo,
                      get_session_store)
from app.services import suspension

from .schemas import SetActiveCompanyIn, SetActiveOrgIn
from .security import get_current_session

router = APIRouter(prefix="/api/v1/session", tags=["session"])


def _active_memberships(memberships, user_id, org_id):
    return [m for m in memberships.list_for_user_in_org(user_id, org_id)
            if m.status == "active"]


@router.post("/active-org")
def set_active_org(body: SetActiveOrgIn, session=Depends(get_current_session),
                   memberships=Depends(get_membership_repo),
                   orgs=Depends(get_org_repo),
                   store=Depends(get_session_store)):
    if not _active_memberships(memberships, session.user_id, body.org_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "You are not a member of this organization")
    org = orgs.get(body.org_id)
    if suspension.is_org_suspended(org):
        raise HTTPException(status.HTTP_403_FORBIDDEN, {
            "code": suspension.ORG_CODE,
            "message": suspension.org_message(org.name)})
    store.set_active(session.session_id, active_org_id=body.org_id,
                     active_company_id=None)
    return {"active_org_id": str(body.org_id), "active_company_id": None}


@router.post("/active-company")
def set_active_company(body: SetActiveCompanyIn,
                       session=Depends(get_current_session),
                       companies=Depends(get_company_repo),
                       memberships=Depends(get_membership_repo),
                       store=Depends(get_session_store)):
    if session.active_org_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Select an organization first")
    company = companies.get(body.company_id)
    if company is None or company.org_id != session.active_org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Company not found in the active organization")
    mems = _active_memberships(memberships, session.user_id, session.active_org_id)
    allowed = any(m.company_id is None or m.company_id == body.company_id
                  for m in mems)
    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "You do not have access to this company")
    store.set_active(session.session_id, active_org_id=session.active_org_id,
                     active_company_id=body.company_id)
    return {"active_org_id": str(session.active_org_id),
            "active_company_id": str(body.company_id)}
