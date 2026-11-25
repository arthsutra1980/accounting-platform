"""Onboarding + org management: orgs, companies, invitations, users (B3.2/3/5).

These are **identity-plane** routes (ADR-0018): they manage who-can-see-what and
run under application checks, not tenant RLS, so they do not use
``tenant_context``. Authorization is per-org via ``assert_org_permission``
(``org:manage`` to create companies, ``users:manage`` for invites/user admin).
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import (get_company_repo, get_email_sender, get_invitation_repo,
                      get_membership_repo, get_org_repo, get_session_store,
                      get_settings, get_user_repo)
from app.ports.company_repo import DuplicateGSTIN
from app.ports.session_store import SessionData
from app.services import authz
from app.services.invitations import (InvitationError, generate_invitation,
                                      resend_invitation)

from .schemas import CompanyCreateIn, InviteIn, ManageUserIn, OrgIn
from .security import assert_org_permission, get_current_session, get_current_user
from .serializers import (company_dict, invitation_dict, membership_dict,
                          org_dict, user_dict)

router = APIRouter(prefix="/api", tags=["orgs"])

Session = Annotated[SessionData, Depends(get_current_session)]


def _invite_link(settings, token: str) -> str:
    return f"{settings.app_base_url}/invitations/accept?token={token}"


# --- org + first company (B3.2) ---------------------------------------------
@router.post("/orgs", status_code=201)
def create_org(body: OrgIn, session: Session, user=Depends(get_current_user),
               orgs=Depends(get_org_repo), memberships=Depends(get_membership_repo),
               store=Depends(get_session_store)):
    """Any signed-in user may create an org; they become its org admin, and the
    session's active org switches to it (active company left for the next step)."""
    org = orgs.create(name=body.name, org_type=body.org_type)
    memberships.create(user_id=user.id, org_id=org.id, company_id=None,
                       role="org_admin", status="active")
    store.set_active(session.session_id, active_org_id=org.id,
                     active_company_id=None)
    return {"org": org_dict(org), "active_org_id": str(org.id)}


@router.post("/orgs/{org_id}/companies", status_code=201)
def create_company(org_id: uuid.UUID, body: CompanyCreateIn, session: Session,
                   companies=Depends(get_company_repo),
                   memberships=Depends(get_membership_repo),
                   store=Depends(get_session_store)):
    """Create a company under an org the caller administers; the session's active
    company switches to it."""
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.ORG_MANAGE)
    try:
        company = companies.create(org_id, body.model_dump())
    except DuplicateGSTIN as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    store.set_active(session.session_id, active_org_id=org_id,
                     active_company_id=company.id)
    return {"company": company_dict(company), "active_company_id": str(company.id)}


# --- invitations (B3.3) ------------------------------------------------------
@router.post("/orgs/{org_id}/invitations", status_code=201)
def create_invitation(org_id: uuid.UUID, body: InviteIn, session: Session,
                      user=Depends(get_current_user),
                      invitations=Depends(get_invitation_repo),
                      users=Depends(get_user_repo),
                      memberships=Depends(get_membership_repo),
                      email_sender=Depends(get_email_sender),
                      settings=Depends(get_settings)):
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    # mode="json" serialises company_id UUIDs to strings for the JSONB column.
    grants = [g.model_dump(mode="json") for g in body.grants]
    try:
        inv, token = generate_invitation(
            invitations, users, memberships, org_id=org_id, email=body.email,
            grants=grants, invited_by=user.id)
    except InvitationError as exc:
        code = (status.HTTP_409_CONFLICT if exc.code == "duplicate"
                else status.HTTP_400_BAD_REQUEST)
        raise HTTPException(code, str(exc)) from exc
    link = _invite_link(settings, token)
    email_sender.send(
        to=inv.email, subject="You've been invited to LedgerFlow",
        text=(f"You have been invited to join an organization on LedgerFlow.\n\n"
              f"Accept the invitation by signing in with Google:\n{link}\n\n"
              f"This link expires on {inv.expires_at.date().isoformat()}."))
    return invitation_dict(inv)


@router.get("/orgs/{org_id}/invitations")
def list_invitations(org_id: uuid.UUID, session: Session,
                     invitations=Depends(get_invitation_repo),
                     memberships=Depends(get_membership_repo)):
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    return {"invitations": [invitation_dict(i)
                            for i in invitations.list_for_org(org_id)]}


@router.post("/orgs/{org_id}/invitations/{invitation_id}/resend")
def resend_invite(org_id: uuid.UUID, invitation_id: uuid.UUID, session: Session,
                  invitations=Depends(get_invitation_repo),
                  memberships=Depends(get_membership_repo),
                  email_sender=Depends(get_email_sender),
                  settings=Depends(get_settings)):
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    inv = invitations.get(invitation_id)
    if inv is None or inv.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    inv, token = resend_invitation(invitations, invitation_id=invitation_id)
    link = _invite_link(settings, token)
    email_sender.send(
        to=inv.email, subject="Your LedgerFlow invitation (resent)",
        text=f"Accept your invitation by signing in with Google:\n{link}")
    return invitation_dict(inv)


# --- users & access (B3.5) ---------------------------------------------------
@router.get("/orgs/{org_id}/users")
def list_users(org_id: uuid.UUID, session: Session,
               memberships=Depends(get_membership_repo),
               users=Depends(get_user_repo)):
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    mems = memberships.list_for_org(org_id)
    cache: dict = {}

    def _u(uid):
        if uid not in cache:
            cache[uid] = users.get(uid)
        return cache[uid]

    rows = []
    for m in mems:
        u = _u(m.user_id)
        rows.append({**membership_dict(m),
                     "user": user_dict(u) if u else None})
    return {"users": rows}


@router.patch("/orgs/{org_id}/users")
def manage_user(org_id: uuid.UUID, body: ManageUserIn, session: Session,
                memberships=Depends(get_membership_repo),
                store=Depends(get_session_store)):
    """Reassign a membership's role/company, or **revoke** it (soft-deactivate +
    destroy the user's sessions → access lost on their next request; authored
    records are retained)."""
    assert_org_permission(memberships=memberships, session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    mem = memberships.get(body.membership_id)
    if mem is None or mem.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Membership not found")

    if body.action == "revoke":
        updated = memberships.set_status(body.membership_id, "revoked")
        store.destroy_all_for_user(mem.user_id)     # instant revoke
        return {"membership": membership_dict(updated), "revoked": True}

    # reassign
    updated = memberships.reassign(body.membership_id, role=body.role,
                                   company_id=body.company_id)
    return {"membership": membership_dict(updated)}
