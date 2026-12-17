"""Auth endpoints: Google OAuth login/callback, logout, and /me (B2.3).

Flow (ADR-0015, Authorization Code + PKCE, backend-mediated):
  GET  /api/auth/login    → redirect to Google; stash state+PKCE in a signed cookie
  GET  /api/auth/callback → validate state, exchange code, upsert user, accept any
                            matching invite (B3.4), create a server session, set the
                            session cookie, redirect to the app. A failed
                            callback redirects to /login?error=… (or into the
                            app if a session is already live) and logs why
  POST /api/auth/logout   → destroy the session, clear the cookie
  GET  /api/auth/me       → the signed-in user + memberships + active context
"""
from __future__ import annotations

import logging
import time
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from app.adapters.storage.signed_links import (LinkExpired, LinkInvalid,
                                               link_key, read_notice_token)
from app.deps import (get_company_repo, get_identity_provider,
                      get_invitation_repo, get_membership_repo, get_org_repo,
                      get_session_store, get_settings, get_user_repo)
from app.ports.session_store import SessionData
from app.security import (clear_oauth_cookie, clear_session_cookie,
                          has_oauth_cookie,
                          read_oauth_cookie, read_session_cookie,
                          set_oauth_cookie, set_session_cookie)
from app.services import suspension
from app.services.authz import permissions_for
from app.services.identity import pick_active_context, upsert_user_from_identity
from app.services.invitations import accept_invitations_for_user

from .security import get_current_session, notice_token

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
_log = logging.getLogger(__name__)


def _user_dict(u) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name,
            "status": u.status, "is_platform_admin": u.is_platform_admin}


def _membership_dict(m) -> dict:
    return {"id": str(m.id), "org_id": str(m.org_id),
            "company_id": None if m.company_id is None else str(m.company_id),
            "role": m.role, "status": m.status}


def _org_dict(o) -> dict:
    return {"id": str(o.id), "name": o.name, "org_type": o.org_type}


def _company_dict(c) -> dict:
    return {"id": str(c.id), "org_id": str(c.org_id), "name": c.name,
            "gstin": c.gstin, "state_code": c.state_code,
            "registration_type": c.registration_type,
            "gst_filing_frequency": c.gst_filing_frequency}


def _openable(companies: list, org_mems: list) -> list:
    """The companies the caller can open (plan 0020 AC3): every one with an
    active org-wide membership, else only those granted individually."""
    granted = {m.company_id for m in org_mems if m.status == "active"}
    if None in granted:
        return companies
    return [c for c in companies if c.id in granted]


@router.get("/login")
def login(settings=Depends(get_settings), idp=Depends(get_identity_provider)):
    """Begin Google sign-in: redirect to consent, stashing state + PKCE."""
    challenge = idp.start_login()
    resp = RedirectResponse(challenge.authorization_url, status_code=307)
    set_oauth_cookie(resp, settings, state=challenge.state,
                     code_verifier=challenge.code_verifier)
    return resp


def _login_error_redirect(request: Request, settings, store, *,
                          reason: str, error: str) -> RedirectResponse:
    """A failed callback is a browser page, so never answer it with raw JSON.

    If the browser already holds a live session (a repeat hit on a used callback
    URL: double request, reload, back button), the sign-in already succeeded, so
    send it into the app. Otherwise bounce to the login page with a short error
    code the page turns into a message. Either way, log why.
    """
    sid = read_session_cookie(request, settings)
    if sid and store.get(sid) is not None:
        # warning, not info: no logging config, so only WARNING+ reaches the logs
        _log.warning("oauth callback: %s, but session is live; continuing",
                     reason)
        resp = RedirectResponse(settings.app_base_url, status_code=307)
    else:
        _log.warning("oauth callback failed: %s", reason)
        base = settings.app_base_url.rstrip("/")
        resp = RedirectResponse(f"{base}/login?error={error}", status_code=307)
    clear_oauth_cookie(resp, settings)
    return resp


def _state_failure(request: Request, settings, state: str) -> Optional[str]:
    """Why the OAuth transaction cookie does not vouch for ``state``, or None."""
    if not has_oauth_cookie(request):
        return "no oauth cookie"
    tx = read_oauth_cookie(request, settings)
    if not tx:
        return "oauth cookie expired or bad signature"
    if tx.get("state") != state:
        return "state mismatch"
    return None


def _blocked_redirect(settings, *, error: str, kind: str,
                      target_id) -> RedirectResponse:
    """No session for a suspended sign-in. The URL carries the error code and
    an opaque notice token, never the reason (plan 0023 AC2)."""
    base = settings.app_base_url.rstrip("/")
    resp = RedirectResponse(
        f"{base}/login?error={error}"
        f"&notice={notice_token(settings, kind, target_id)}", status_code=307)
    clear_oauth_cookie(resp, settings)
    return resp


@router.get("/callback")
def callback(request: Request, code: Optional[str] = None,
             state: Optional[str] = None, error: Optional[str] = None,
             settings=Depends(get_settings), idp=Depends(get_identity_provider),
             users=Depends(get_user_repo), memberships=Depends(get_membership_repo),
             invitations=Depends(get_invitation_repo),
             orgs=Depends(get_org_repo),
             store=Depends(get_session_store)):
    if error or not code or not state:
        # Google returns ?error=access_denied when the user cancels consent.
        return _login_error_redirect(
            request, settings, store,
            reason=f"google error {error!r}" if error else "missing code or state",
            error="cancelled" if error else "failed")
    why = _state_failure(request, settings, state)
    if why:
        return _login_error_redirect(request, settings, store,
                                     reason=why, error="expired")
    tx = read_oauth_cookie(request, settings)
    try:
        identity = idp.exchange_code(code=code, code_verifier=tx["code_verifier"])
    except ValueError as exc:
        return _login_error_redirect(request, settings, store,
                                     reason=f"code exchange failed: {exc}",
                                     error="failed")

    user = upsert_user_from_identity(users, identity)
    # Accept any pending invitations addressed to this verified email (B3.4):
    # activates the invited memberships so the user lands in the granted orgs.
    accept_invitations_for_user(invitations, memberships, user=user,
                                email=identity.email)

    if suspension.is_user_blocked(user):
        return _blocked_redirect(settings, error="suspended", kind="user",
                                 target_id=user.id)
    mems = memberships.list_for_user(user.id)
    member_of = [m.org_id for m in mems if m.status == "active"]
    suspended = {oid for oid in set(member_of)
                 if suspension.is_org_suspended(orgs.get(oid))}
    # A platform admin with no org left to open signs in without one and goes to
    # the admin area, else suspending their org would lock them out (AC2a).
    no_open_org = suspended.issuperset(member_of)
    if member_of and no_open_org and not user.is_platform_admin:
        return _blocked_redirect(settings, error="org_suspended", kind="org",
                                 target_id=member_of[0])
    org_id, company_id = pick_active_context(mems, suspended)
    session = store.create(user_id=user.id, active_org_id=org_id,
                           active_company_id=company_id)

    target = (f"{settings.app_base_url.rstrip('/')}/admin"
              if user.is_platform_admin and no_open_org
              else settings.app_base_url)
    resp = RedirectResponse(target, status_code=307)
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


@router.get("/suspension-notice")
def suspension_notice(response: Response, token: str = "",
                      settings=Depends(get_settings),
                      users=Depends(get_user_repo),
                      orgs=Depends(get_org_repo)):
    """Why the holder of a notice token is blocked, read live (no session)."""
    no_store = {"Cache-Control": "no-store"}
    response.headers.update(no_store)
    not_found = HTTPException(status.HTTP_404_NOT_FOUND,
                              {"code": "notice_not_found"}, headers=no_store)
    try:
        kind, target_id = read_notice_token(
            link_key(settings.session_secret, settings.blob_url_secret),
            token, now=time.time())
    except (LinkInvalid, LinkExpired):
        raise not_found from None
    target = users.get(target_id) if kind == "user" else orgs.get(target_id)
    if target is None:
        raise not_found
    if kind == "user":
        if not suspension.is_user_blocked(target):
            return {"kind": kind, "active": True}
        body = {"kind": kind, "message": suspension.USER_MESSAGE}
    else:
        if not suspension.is_org_suspended(target):
            return {"kind": kind, "active": True}
        body = {"kind": kind, "message": suspension.org_message(target.name),
                "org_name": target.name}
    body["reason"] = target.suspension_reason
    body["suspended_at"] = (None if target.suspended_at is None
                            else target.suspended_at.isoformat())
    return body


@router.get("/me")
def me(session: Annotated[SessionData, Depends(get_current_session)],
       users=Depends(get_user_repo), memberships=Depends(get_membership_repo),
       orgs=Depends(get_org_repo), companies=Depends(get_company_repo)):
    user = users.get(session.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    mems = memberships.list_for_user(user.id)
    user_orgs = orgs.list_for_user(user.id)
    org_mems = [m for m in mems if m.org_id == session.active_org_id]
    comps = (_openable(companies.list_for_org(session.active_org_id), org_mems)
             if session.active_org_id else [])
    return {
        "user": _user_dict(user),
        "memberships": [_membership_dict(m) for m in mems],
        "orgs": [_org_dict(o) for o in user_orgs
                 if not suspension.is_org_suspended(o)],
        "companies": [_company_dict(c) for c in comps],
        "active_org_id": None if session.active_org_id is None
        else str(session.active_org_id),
        "active_company_id": None if session.active_company_id is None
        else str(session.active_company_id),
        # Plan 0011 M10 (additive): the permissions held in the active context.
        "permissions": sorted(permissions_for(
            org_mems, session.active_company_id))
        if session.active_org_id else [],
    }
