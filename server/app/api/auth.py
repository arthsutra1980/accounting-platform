"""Auth endpoints: Google OAuth login/callback, logout, and /me (B2.3).

Flow (ADR-0015, Authorization Code + PKCE, backend-mediated):
  GET  /api/auth/login    → redirect to Google; stash state+PKCE in a signed cookie
  GET  /api/auth/callback → validate state, exchange code, upsert user, accept any
                            matching invite (B3.4), create a server session, set the
                            session cookie, redirect to the app
  POST /api/auth/logout   → destroy the session, clear the cookie
  GET  /api/auth/me       → the signed-in user + memberships + active context
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from app.deps import (get_company_repo, get_identity_provider,
                      get_invitation_repo, get_membership_repo, get_org_repo,
                      get_session_store, get_settings, get_user_repo)
from app.ports.session_store import SessionData
from app.security import (clear_oauth_cookie, clear_session_cookie,
                          read_oauth_cookie, read_session_cookie,
                          set_oauth_cookie, set_session_cookie)
from app.services.authz import permissions_for
from app.services.identity import pick_active_context, upsert_user_from_identity
from app.services.invitations import accept_invitations_for_user

from .security import get_current_session

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _user_dict(u) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name, "status": u.status}


def _membership_dict(m) -> dict:
    return {"id": str(m.id), "org_id": str(m.org_id),
            "company_id": None if m.company_id is None else str(m.company_id),
            "role": m.role, "status": m.status}


def _org_dict(o) -> dict:
    return {"id": str(o.id), "name": o.name, "org_type": o.org_type}


def _company_dict(c) -> dict:
    return {"id": str(c.id), "org_id": str(c.org_id), "name": c.name,
            "gstin": c.gstin, "state_code": c.state_code}


@router.get("/login")
def login(settings=Depends(get_settings), idp=Depends(get_identity_provider)):
    """Begin Google sign-in: redirect to consent, stashing state + PKCE."""
    challenge = idp.start_login()
    resp = RedirectResponse(challenge.authorization_url, status_code=307)
    set_oauth_cookie(resp, settings, state=challenge.state,
                     code_verifier=challenge.code_verifier)
    return resp


@router.get("/callback")
def callback(request: Request, code: str, state: str,
             settings=Depends(get_settings), idp=Depends(get_identity_provider),
             users=Depends(get_user_repo), memberships=Depends(get_membership_repo),
             invitations=Depends(get_invitation_repo),
             store=Depends(get_session_store)):
    tx = read_oauth_cookie(request, settings)
    if not tx or tx.get("state") != state:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Invalid or expired OAuth state")
    try:
        identity = idp.exchange_code(code=code, code_verifier=tx["code_verifier"])
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Sign-in failed: {exc}") from exc

    user = upsert_user_from_identity(users, identity)
    # Accept any pending invitations addressed to this verified email (B3.4):
    # activates the invited memberships so the user lands in the granted orgs.
    accept_invitations_for_user(invitations, memberships, user=user,
                                email=identity.email)

    mems = memberships.list_for_user(user.id)
    org_id, company_id = pick_active_context(mems)
    session = store.create(user_id=user.id, active_org_id=org_id,
                           active_company_id=company_id)

    resp = RedirectResponse(settings.app_base_url, status_code=307)
    set_session_cookie(resp, settings, session.session_id)
    clear_oauth_cookie(resp, settings)
    return resp


@router.post("/logout")
def logout(request: Request, response: Response, settings=Depends(get_settings),
           store=Depends(get_session_store)):
    sid = read_session_cookie(request, settings)
    if sid:
        store.destroy(sid)
    clear_session_cookie(response, settings)
    return {"ok": True}


@router.get("/me")
def me(session: Annotated[SessionData, Depends(get_current_session)],
       users=Depends(get_user_repo), memberships=Depends(get_membership_repo),
       orgs=Depends(get_org_repo), companies=Depends(get_company_repo)):
    user = users.get(session.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    mems = memberships.list_for_user(user.id)
    user_orgs = orgs.list_for_user(user.id)
    comps = (companies.list_for_org(session.active_org_id)
             if session.active_org_id else [])
    return {
        "user": _user_dict(user),
        "memberships": [_membership_dict(m) for m in mems],
        "orgs": [_org_dict(o) for o in user_orgs],
        "companies": [_company_dict(c) for c in comps],
        "active_org_id": None if session.active_org_id is None
        else str(session.active_org_id),
        "active_company_id": None if session.active_company_id is None
        else str(session.active_company_id),
        # Plan 0011 M10 (additive): the permissions held in the active context.
        "permissions": sorted(permissions_for(
            [m for m in mems if m.org_id == session.active_org_id],
            session.active_company_id)) if session.active_org_id else [],
    }
