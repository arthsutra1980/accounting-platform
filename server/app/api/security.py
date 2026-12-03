"""Request-scoped auth/session/authz dependencies (B2.5, B2.6).

The request pipeline (ADR-0018): cookie → Redis session (``get_current_session``)
→ tenant-context GUCs on the request txn (``tenant_context``) → per-company
permission check (``require_permission``) → handler. Identity-plane routes use
the session/user dependencies but skip ``tenant_context`` (their tables are not
under tenant RLS — the two-plane model).

Because FastAPI caches a dependency result per request, ``get_db`` resolves once
and every repo + ``tenant_context`` share the one session/transaction — so the
GUCs ``tenant_context`` sets apply to every tenant-data query in the request.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status

from app.adapters.persistence.db import set_rls_context
from app.deps import (get_company_repo, get_db, get_membership_repo,
                      get_session_store, get_settings, get_user_repo)
from app.domain.config import CompanyConfig
from app.ports.dto import User
from app.ports.session_store import SessionData
from app.security import read_session_cookie
from app.services.authz import permissions_for
from app.services.extraction_job import company_config


def get_current_session(request: Request, settings=Depends(get_settings),
                        store=Depends(get_session_store)) -> SessionData:
    """Resolve the signed session cookie to its server-side session, or 401.

    A destroyed session (admin revoke / logout) is simply absent in Redis, so
    this 401s on the user's very next request — the instant-revoke guarantee.
    """
    sid = read_session_cookie(request, settings)
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    session = store.get(sid)
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    return session


def get_current_user(session: SessionData = Depends(get_current_session),
                     users=Depends(get_user_repo)) -> User:
    """The signed-in user. 401 if the row is gone or disabled."""
    user = users.get(session.user_id)
    if user is None or user.status == "disabled":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not active")
    return user


def tenant_context(db=Depends(get_db),
                   session: SessionData = Depends(get_current_session)) -> SessionData:
    """Set the RLS GUCs for the active org + company on the request's txn, so
    every tenant-data query is scoped to the active company (ADR-0013/0018)."""
    set_rls_context(db, session.active_org_id, session.active_company_id)
    return session


def assert_org_permission(*, memberships, session: SessionData, org_id,
                          permission: str, active_company_id=None) -> None:
    """Enforce ``permission`` for the caller in a specific (path) org, regardless
    of the session's active org — used by org-management routes that address an
    org by id. Raises 403 if the caller lacks it."""
    mems = memberships.list_for_user_in_org(session.user_id, org_id)
    if permission not in permissions_for(mems, active_company_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")


def active_company_cfg(session: SessionData = Depends(get_current_session),
                       companies=Depends(get_company_repo)) -> CompanyConfig:
    """The active company's accounting config (``CompanyConfig``) for the invoice
    path. 400 if no company is active. The handler wraps its work in
    ``domain.config.use_company`` so classify/exporters post into this company —
    never the process-global seed (B4.3)."""
    if session.active_company_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Select a company first")
    c = companies.get(session.active_company_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active company not found")
    return company_config(c)


def require_permission(permission: str):
    """Authz dependency factory: the caller must hold ``permission`` in the
    active company (or via an org-scoped admin membership), else 403.

    A worker without the role → 403; an org admin → allowed; a user acting in a
    company they have no membership in → 403 (cross-company denied).
    """
    def dependency(session: SessionData = Depends(get_current_session),
                   memberships=Depends(get_membership_repo)) -> SessionData:
        if session.active_org_id is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "No active organization")
        mems = memberships.list_for_user_in_org(session.user_id,
                                                session.active_org_id)
        if permission not in permissions_for(mems, session.active_company_id):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Insufficient permissions")
        return session

    return dependency


def get_permissions(session: SessionData = Depends(get_current_session),
                    memberships=Depends(get_membership_repo)) -> set:
    """The permissions the caller holds in the active company (for handlers
    that vary their answer by permission, e.g. ``can_add_mapping``)."""
    if session.active_org_id is None:
        return set()
    return set(permissions_for(memberships.list_for_user_in_org(
        session.user_id, session.active_org_id), session.active_company_id))
