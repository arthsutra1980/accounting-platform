"""Onboarding + org management: orgs, companies, invitations, users (B3.2/3/5).

These are **identity-plane** routes (ADR-0018): they manage who-can-see-what and
run under application checks, not tenant RLS, so they do not use
``tenant_context``. Authorization is per-org via ``assert_org_permission``
(``companies:create`` to add companies, ``users:manage`` for invites/user admin).
"""
from __future__ import annotations

import uuid
from typing import Annotated, Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.adapters.persistence.db import set_rls_context
from app.deps import (get_account_group_repo, get_audit_log_repo,
                      get_company_repo, get_db,
                      get_email_sender, get_financial_period_repo,
                      get_financial_year_repo, get_invitation_repo,
                      get_ledger_repo, get_membership_repo, get_org_repo,
                      get_session_store, get_settings, get_user_repo,
                      get_voucher_type_repo)
from app.ports.company_repo import DuplicateGSTIN
from app.ports.session_store import SessionData
from app.services import authz, company_setup
from app.services import company as company_service
from app.services.email_templates import invite_email, invite_labels
from app.services.invitations import (InvitationError, generate_invitation,
                                      resend_invitation)

from .schemas import InviteIn, ManageUserIn, OrgIn
from .security import assert_org_permission, get_current_session, get_current_user
from .serializers import (company_dict, financial_year_dict, invitation_dict,
                          membership_dict, org_dict, user_dict)

router = APIRouter(prefix="/api/v1", tags=["orgs"])

Session = Annotated[SessionData, Depends(get_current_session)]


def _invite_link(settings, token: str) -> str:
    # Links to the FRONTEND accept page (Next.js route /invite/accept), not the
    # backend API. The page then POSTs the token to /api/v1/invitations/accept.
    return f"{settings.app_base_url}/invite/accept?token={token}"


def _display_name(user) -> str:
    """A person's display name: their name, else the email local-part."""
    if user is None:
        return "A Ledgerline admin"
    return user.name or (user.email.split("@", 1)[0] if user.email else "A Ledgerline admin")


def _send_invite_email(email_sender, settings, *, orgs, companies, inviter_name,
                       org_id, grants, email, token, expires_at) -> None:
    """Render + send the branded invite email, shared by invite + resend.

    ``grants`` is the stored/serialised form (list of {company_id: str|None,
    role}); company ids are resolved to names for the copy.
    """
    org = orgs.get(org_id)
    org_name = org.name if org else "your organization"
    resolved = []
    for g in grants:
        cid = g.get("company_id")
        company_name = None
        if cid:
            c = companies.get(uuid.UUID(cid) if isinstance(cid, str) else cid)
            company_name = c.name if c else None
        resolved.append((g["role"], company_name))
    role_label, company_label = invite_labels(resolved)
    subject, text, html = invite_email(
        inviter_name=inviter_name, org_name=org_name, role_label=role_label,
        company_label=company_label, accept_url=_invite_link(settings, token),
        expires_on=expires_at.strftime("%d %b %Y"))
    email_sender.send(to=email, subject=subject, text=text, html=html)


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
def create_company(org_id: uuid.UUID, session: Session,
                   body: Dict[str, Any] = Body(...),
                   db=Depends(get_db),
                   companies=Depends(get_company_repo),
                   memberships=Depends(get_membership_repo),
                   orgs=Depends(get_org_repo),
                   store=Depends(get_session_store),
                   group_repo=Depends(get_account_group_repo),
                   ledger_repo=Depends(get_ledger_repo),
                   voucher_type_repo=Depends(get_voucher_type_repo),
                   fy_repo=Depends(get_financial_year_repo),
                   period_repo=Depends(get_financial_period_repo),
                   audit_repo=Depends(get_audit_log_repo)):
    """Create a company under an org the caller may add to; the session's active
    company switches to it. In the same transaction (plan 0010 K3, ADR-0028) the
    company's chart of accounts is seeded and its first financial year created
    (from ``fy_start``, else 1 April of the current Indian FY) — any failure
    rolls the company back too.

    The body is taken as a raw object (like K2) so every rule of plan 0020 AC1,
    unknown keys included, answers a 422 with a string ``detail``."""
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
                          permission=authz.COMPANIES_CREATE)
    try:
        data = company_service.clean_new_company(body)
        start = (company_setup.parse_fy_start(data["fy_start"])
                 or company_setup.default_fy_start(company_setup.today()))
    except (company_service.CompanyInputError,
            company_setup.FYInputError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    data["fy_start"] = start.isoformat()
    try:
        company_service.check_name_free(companies, org_id, data["name"])
        company = companies.create(org_id, data)
    except (company_service.CompanyConflict, DuplicateGSTIN) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    # Tenant-data writes below run under the NEW company's RLS context (the
    # same GUC seam ``tenant_context`` uses), inside this request's transaction.
    set_rls_context(db, org_id, company.id)
    fy = company_setup.setup_books(
        org_id=org_id, company_id=company.id, start=start, groups=group_repo,
        ledgers=ledger_repo, voucher_types=voucher_type_repo, fy_repo=fy_repo,
        period_repo=period_repo)
    company_service.record_created(company, audit_repo=audit_repo,
                                   actor_user_id=session.user_id)
    store.set_active(session.session_id, active_org_id=org_id,
                     active_company_id=company.id)
    return {"company": company_dict(company), "active_company_id": str(company.id),
            "financial_year": financial_year_dict(fy)}


# --- invitations (B3.3) ------------------------------------------------------
@router.post("/orgs/{org_id}/invitations", status_code=201)
def create_invitation(org_id: uuid.UUID, body: InviteIn, session: Session,
                      user=Depends(get_current_user),
                      invitations=Depends(get_invitation_repo),
                      users=Depends(get_user_repo),
                      memberships=Depends(get_membership_repo),
                      orgs=Depends(get_org_repo),
                      companies=Depends(get_company_repo),
                      email_sender=Depends(get_email_sender),
                      settings=Depends(get_settings)):
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    # mode="json" serialises company_id UUIDs to strings for the JSONB column.
    grants = [g.model_dump(mode="json") for g in body.grants]
    try:
        inv, token = generate_invitation(
            invitations, users, memberships, org_id=org_id, email=body.email,
            grants=grants, invited_by=user.id)
    except InvitationError as exc:
        if exc.code == "role_not_assignable":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                {"code": exc.code,
                                 "message": str(exc)}) from exc
        code = (status.HTTP_409_CONFLICT if exc.code == "duplicate"
                else status.HTTP_400_BAD_REQUEST)
        raise HTTPException(code, str(exc)) from exc
    _send_invite_email(email_sender, settings, orgs=orgs, companies=companies,
                       inviter_name=_display_name(user), org_id=org_id,
                       grants=grants, email=inv.email, token=token,
                       expires_at=inv.expires_at)
    return invitation_dict(inv)


@router.get("/orgs/{org_id}/invitations")
def list_invitations(org_id: uuid.UUID, session: Session,
                     invitations=Depends(get_invitation_repo),
                     memberships=Depends(get_membership_repo),
                     orgs=Depends(get_org_repo)):
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    return {"invitations": [invitation_dict(i)
                            for i in invitations.list_for_org(org_id)]}


@router.post("/orgs/{org_id}/invitations/{invitation_id}/resend")
def resend_invite(org_id: uuid.UUID, invitation_id: uuid.UUID, session: Session,
                  invitations=Depends(get_invitation_repo),
                  memberships=Depends(get_membership_repo),
                  users=Depends(get_user_repo),
                  orgs=Depends(get_org_repo),
                  companies=Depends(get_company_repo),
                  email_sender=Depends(get_email_sender),
                  settings=Depends(get_settings)):
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    inv = invitations.get(invitation_id)
    if inv is None or inv.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    inv, token = resend_invitation(invitations, invitation_id=invitation_id)
    inviter = users.get(inv.invited_by) if inv.invited_by else None
    _send_invite_email(email_sender, settings, orgs=orgs, companies=companies,
                       inviter_name=_display_name(inviter), org_id=org_id,
                       grants=inv.grants, email=inv.email, token=token,
                       expires_at=inv.expires_at)
    return invitation_dict(inv)


# --- users & access (B3.5) ---------------------------------------------------
@router.get("/orgs/{org_id}/users")
def list_users(org_id: uuid.UUID, session: Session,
               memberships=Depends(get_membership_repo),
               orgs=Depends(get_org_repo),
               users=Depends(get_user_repo)):
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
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
                orgs=Depends(get_org_repo),
                store=Depends(get_session_store)):
    """Reassign a membership's role/company, or **revoke** it (soft-deactivate +
    destroy the user's sessions → access lost on their next request; authored
    records are retained)."""
    assert_org_permission(memberships=memberships, orgs=orgs,
                          session=session, org_id=org_id,
                          permission=authz.USERS_MANAGE)
    mem = memberships.get(body.membership_id)
    if mem is None or mem.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Membership not found")

    if body.action == "revoke":
        updated = memberships.set_status(body.membership_id, "revoked")
        store.destroy_all_for_user(mem.user_id)     # instant revoke
        return {"membership": membership_dict(updated), "revoked": True}

    # reassign
    if body.role in authz.UNASSIGNABLE_ROLES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            {"code": "role_not_assignable",
                             "message": "That role cannot be assigned."})
    updated = memberships.reassign(body.membership_id, role=body.role,
                                   company_id=body.company_id)
    return {"membership": membership_dict(updated)}
