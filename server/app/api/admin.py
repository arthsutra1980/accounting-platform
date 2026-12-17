"""Platform admin API (plan 0023 AC5, ADR-0046).

Every route sits behind ``require_platform_admin`` (the flag is read from the DB
on each request). No route uses ``tenant_context``. Most are identity plane only;
the jobs and storage routes reach documents one company at a time under that
company's RLS context (never a bypass). Granting admin is CLI-only — there is no route for it.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, StrictInt

from app.adapters.persistence.db import set_rls_context
from app.deps import (get_admin_read_repo, get_company_repo, get_db,
                      get_document_repo, get_membership_repo, get_on_commit,
                      get_org_repo, get_platform_audit_repo,
                      get_platform_settings_repo, get_retention_repo,
                      get_session_store, get_task_queue, get_tenant_work,
                      get_user_repo)
from app.domain import document_status
from app.ports.task_queue import TaskQueue
from app.services import (admin_jobs, extraction_job, storage_quota,
                          suspension)

from .security import require_platform_admin

PREFIX = "/api/v1/admin"

router = APIRouter(prefix=PREFIX, tags=["admin"],
                   dependencies=[Depends(require_platform_admin)])

Actor = Depends(require_platform_admin)            # cached: one check a request


class AdminNoStoreMiddleware:
    """``Cache-Control: no-store`` on every admin response, errors included."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(PREFIX):
            return await self.app(scope, receive, send)

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() != b"cache-control"]
                message = {**message, "headers": headers
                           + [(b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, receive, _send)


class ReasonIn(BaseModel):
    # validated by the service, so the API and any other caller agree
    reason: Optional[str] = None


class Paging:
    def __init__(self, page: int = Query(1, ge=1),
                 page_size: int = Query(50, ge=1, le=200)) -> None:
        self.page, self.page_size = page, page_size
        self.limit, self.offset = page_size, (page - 1) * page_size

    def envelope(self, items: list, total: int) -> dict:
        return {"items": items, "total": total, "page": self.page,
                "page_size": self.page_size}


def _not_found(code: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, {"code": code})


def _run(action, **kwargs):
    """Call a suspension service action, mapping its refusals to HTTP."""
    try:
        return action(**kwargs)
    except suspension.TargetNotFound as exc:
        raise _not_found("not_found") from exc
    except suspension.SuspensionConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            {"code": exc.code, "message": str(exc)}) from exc
    except suspension.InvalidReason as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            {"code": "invalid_reason",
                             "message": str(exc)}) from exc


def _email_of(users, user_id) -> Optional[str]:
    user = None if user_id is None else users.get(user_id)
    return None if user is None else user.email


# --- overview, admins, audit -------------------------------------------------
@router.get("/overview")
def overview(reads=Depends(get_admin_read_repo)):
    return reads.overview()


@router.get("/admins")
def admins(users=Depends(get_user_repo)):
    return [{"id": str(u.id), "email": u.email, "name": u.name}
            for u in users.list_platform_admins()]


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


@router.get("/audit")
def audit_log(paging: Paging = Depends(),
              target_type: Optional[str] = None,
              target_id: Optional[uuid.UUID] = None,
              actor_user_id: Optional[uuid.UUID] = None,
              action: Optional[str] = None,
              since: Optional[datetime] = Query(None, alias="from"),
              until: Optional[datetime] = Query(None, alias="to"),
              audit=Depends(get_platform_audit_repo)):
    """Newest first; ``from`` / ``to`` are inclusive instants."""
    rows, total = audit.list(
        target_type=target_type, target_id=target_id,
        actor_user_id=actor_user_id, action=action, since=_aware(since),
        until=_aware(until), limit=paging.limit, offset=paging.offset)
    return paging.envelope([{
        "id": str(a.id), "created_at": a.created_at.isoformat(),
        "actor_user_id": None if a.actor_user_id is None
        else str(a.actor_user_id),
        "actor_label": a.actor_label, "action": a.action,
        "target_type": a.target_type, "target_id": str(a.target_id),
        "reason": a.reason, "before_json": a.before_json,
        "after_json": a.after_json} for a in rows], total)


# --- organizations -----------------------------------------------------------
def _org_detail(org_id: uuid.UUID, reads, orgs, users) -> dict:
    summary = reads.org_summary(org_id)
    if summary is None:
        raise _not_found("not_found")
    org = orgs.get(org_id)
    return {**summary,
            "suspension_reason": org.suspension_reason,
            "suspended_by_email": _email_of(users, org.suspended_by),
            "companies": reads.org_companies(org_id),
            "members": reads.org_members(org_id)}


@router.get("/orgs")
def list_orgs(paging: Paging = Depends(), q: Optional[str] = None,
              status_filter: Optional[Literal["active", "suspended"]] = Query(
                  None, alias="status"),
              reads=Depends(get_admin_read_repo)):
    return paging.envelope(*reads.list_orgs(
        q=q, status=status_filter, limit=paging.limit, offset=paging.offset))


@router.get("/orgs/{org_id}")
def get_org(org_id: uuid.UUID, reads=Depends(get_admin_read_repo),
            orgs=Depends(get_org_repo), users=Depends(get_user_repo)):
    return _org_detail(org_id, reads, orgs, users)


@router.post("/orgs/{org_id}/suspend")
def suspend_org(org_id: uuid.UUID, body: Optional[ReasonIn] = None,
                actor: suspension.Actor = Actor,
                reads=Depends(get_admin_read_repo),
                orgs=Depends(get_org_repo), users=Depends(get_user_repo),
                memberships=Depends(get_membership_repo),
                audit=Depends(get_platform_audit_repo),
                store=Depends(get_session_store),
                on_commit=Depends(get_on_commit)):
    _run(suspension.suspend_org, orgs=orgs, memberships=memberships,
         audit=audit, sessions=store, on_commit=on_commit, target_id=org_id,
         reason=body.reason if body else None, actor=actor)
    return _org_detail(org_id, reads, orgs, users)


@router.post("/orgs/{org_id}/reactivate")
def reactivate_org(org_id: uuid.UUID, body: Optional[ReasonIn] = None,
                   actor: suspension.Actor = Actor,
                   reads=Depends(get_admin_read_repo),
                   orgs=Depends(get_org_repo), users=Depends(get_user_repo),
                   audit=Depends(get_platform_audit_repo)):
    _run(suspension.reactivate_org, orgs=orgs, audit=audit, target_id=org_id,
         reason=body.reason if body else None, actor=actor)
    return _org_detail(org_id, reads, orgs, users)


# --- users -------------------------------------------------------------------
def _user_detail(user_id: uuid.UUID, reads, users, store, *,
                 signing_out: bool = False) -> dict:
    """``signing_out``: the sessions are destroyed once this request commits,
    so report none."""
    summary = reads.user_summary(user_id)
    if summary is None:
        raise _not_found("not_found")
    user = users.get(user_id)
    return {**summary,
            "suspended_at": None if user.suspended_at is None
            else user.suspended_at.isoformat(),
            "suspension_reason": user.suspension_reason,
            "suspended_by_email": _email_of(users, user.suspended_by),
            "memberships": reads.user_memberships(user_id),
            "active_sessions": 0 if signing_out
            else len(store.list_for_user(user_id))}


@router.get("/users")
def list_users(paging: Paging = Depends(), q: Optional[str] = None,
               status_filter: Optional[Literal[
                   "invited", "active", "suspended", "disabled"]] = Query(
                       None, alias="status"),
               reads=Depends(get_admin_read_repo)):
    return paging.envelope(*reads.list_users(
        q=q, status=status_filter, limit=paging.limit, offset=paging.offset))


@router.get("/users/{user_id}")
def get_user(user_id: uuid.UUID, reads=Depends(get_admin_read_repo),
             users=Depends(get_user_repo), store=Depends(get_session_store)):
    return _user_detail(user_id, reads, users, store)


@router.post("/users/{user_id}/suspend")
def suspend_user(user_id: uuid.UUID, body: Optional[ReasonIn] = None,
                 actor: suspension.Actor = Actor,
                 reads=Depends(get_admin_read_repo),
                 users=Depends(get_user_repo),
                 audit=Depends(get_platform_audit_repo),
                 store=Depends(get_session_store),
                 on_commit=Depends(get_on_commit)):
    _run(suspension.suspend_user, users=users, audit=audit, sessions=store,
         on_commit=on_commit, target_id=user_id,
         reason=body.reason if body else None, actor=actor)
    return _user_detail(user_id, reads, users, store, signing_out=True)


@router.post("/users/{user_id}/reactivate")
def reactivate_user(user_id: uuid.UUID, body: Optional[ReasonIn] = None,
                    actor: suspension.Actor = Actor,
                    reads=Depends(get_admin_read_repo),
                    users=Depends(get_user_repo),
                    audit=Depends(get_platform_audit_repo),
                    store=Depends(get_session_store)):
    _run(suspension.reactivate_user, users=users, audit=audit,
         target_id=user_id, reason=body.reason if body else None, actor=actor)
    return _user_detail(user_id, reads, users, store)


@router.post("/users/{user_id}/end-sessions")
def end_sessions(user_id: uuid.UUID, actor: suspension.Actor = Actor,
                 reads=Depends(get_admin_read_repo),
                 users=Depends(get_user_repo),
                 audit=Depends(get_platform_audit_repo),
                 store=Depends(get_session_store),
                 on_commit=Depends(get_on_commit)):
    _run(suspension.end_user_sessions, users=users, audit=audit,
         sessions=store, on_commit=on_commit, target_id=user_id, actor=actor)
    return _user_detail(user_id, reads, users, store, signing_out=True)


# --- OCR jobs (Phase B) ------------------------------------------------------
class TenantRefIn(BaseModel):
    org_id: uuid.UUID
    company_id: uuid.UUID


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT,
                         {"code": code, "message": message})


@router.get("/jobs")
def list_jobs(state: Literal["stuck", "failed", "all_open"] = "all_open",
              org_id: Optional[uuid.UUID] = None,
              reads=Depends(get_admin_read_repo),
              work=Depends(get_tenant_work)):
    """Stuck and / or failed documents, longest idle first, capped at 500.
    Suspended orgs are included (``org_status``)."""
    return admin_jobs.list_jobs(work=work, companies=reads.companies(org_id),
                                state=state)


@router.post("/documents/{document_id}/requeue", status_code=202)
def requeue_job(document_id: uuid.UUID, body: TenantRefIn,
                actor: suspension.Actor = Actor,
                db=Depends(get_db),
                companies=Depends(get_company_repo),
                orgs=Depends(get_org_repo),
                docs=Depends(get_document_repo),
                retention=Depends(get_retention_repo),
                audit=Depends(get_platform_audit_repo),
                on_commit=Depends(get_on_commit),
                task_queue: TaskQueue = Depends(get_task_queue)):
    """Retry a document by hand, with a fresh retry budget (attempts 0)."""
    company = companies.get(body.company_id)
    if company is None or company.org_id != body.org_id:
        raise _not_found("not_found")
    if suspension.is_org_suspended(orgs.get(body.org_id)):
        raise _conflict("org_suspended", "This organization is suspended; "
                        "reactivate it before re-queueing.")
    # this request's transaction, scoped to that one tenant (RLS)
    set_rls_context(db, body.org_id, body.company_id)
    d = docs.get_for_update(document_id)
    if d is None or d.company_id != body.company_id:
        raise _not_found("not_found")
    if (d.discarded_at is not None or d.storage_ref is None
            or not extraction_job.requeue_document(
                docs=docs, retention=retention, on_commit=on_commit,
                queue=task_queue, document=d,
                allowed_from=admin_jobs.REQUEUEABLE)):
        raise _conflict("not_requeueable",
                        "This document cannot be re-queued.")
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="document.requeue", target_type="document",
                 target_id=d.id,
                 before={"status": d.status,
                         "extraction_attempts": d.extraction_attempts},
                 after={"status": document_status.QUEUED,
                        "extraction_attempts": 0})
    return {"document_id": str(d.id), "status": document_status.QUEUED,
            "extraction_attempts": 0}


# --- storage and limits (Phase B) --------------------------------------------
class StorageSettingsIn(BaseModel):
    default_limit_bytes: Optional[StrictInt] = None     # null = no limit
    warn_percent: Optional[StrictInt] = None
    reason: Optional[str] = None


class StorageLimitIn(BaseModel):
    mode: str
    limit_bytes: Optional[StrictInt] = None
    reason: Optional[str] = None


def _checked(action, **kwargs):
    """``_run``, plus the storage rules' 422."""
    try:
        return _run(action, **kwargs)
    except storage_quota.InvalidSetting as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            {"code": "invalid_setting",
                             "message": str(exc)}) from exc


def _settings_dict(current: storage_quota.StorageSettings, users) -> dict:
    return {**current.value(),
            "updated_at": None if current.updated_at is None
            else current.updated_at.isoformat(),
            "updated_by_email": _email_of(users, current.updated_by)}


def _storage_row(org_id: uuid.UUID, company_id: uuid.UUID, *, work, companies,
                 current: storage_quota.StorageSettings) -> dict:
    company = companies.get(company_id)
    with work(org_id, company_id) as repos:
        used, stored = repos.docs.storage_usage(company_id)
        years = repos.retention.context(company_id).years
    return storage_quota.admin_row(company, current, used_bytes=used,
                                   documents_stored=stored,
                                   retention_years=years)


@router.get("/settings/storage")
def get_storage_settings(settings=Depends(get_platform_settings_repo),
                         users=Depends(get_user_repo)):
    return _settings_dict(storage_quota.read_settings(settings), users)


@router.patch("/settings/storage")
def patch_storage_settings(body: StorageSettingsIn,
                           actor: suspension.Actor = Actor,
                           settings=Depends(get_platform_settings_repo),
                           users=Depends(get_user_repo),
                           audit=Depends(get_platform_audit_repo)):
    changes = body.model_dump(exclude_unset=True, exclude={"reason"})
    current = _checked(storage_quota.update_settings, settings=settings,
                       audit=audit, changes=changes, reason=body.reason,
                       actor=actor)
    return _settings_dict(current, users)


@router.get("/storage")
def list_storage(paging: Paging = Depends(),
                 org_id: Optional[uuid.UUID] = None,
                 reads=Depends(get_admin_read_repo),
                 companies=Depends(get_company_repo),
                 settings=Depends(get_platform_settings_repo),
                 work=Depends(get_tenant_work)):
    """Per org (by name, paged), each with its companies; counted now."""
    if org_id is None:
        orgs, total = reads.list_orgs(q=None, status=None, limit=paging.limit,
                                      offset=paging.offset)
    else:
        summary = reads.org_summary(org_id)
        total = 0 if summary is None else 1
        orgs = [summary] if total and paging.offset == 0 else []
    current = storage_quota.read_settings(settings)
    items = []
    for org in orgs:
        oid = uuid.UUID(org["id"])
        rows = [_storage_row(oid, c["company_id"], work=work,
                             companies=companies, current=current)
                for c in reads.companies(oid)]
        items.append({
            "org_id": org["id"], "name": org["name"],
            "used_bytes": sum(r["used_bytes"] for r in rows),
            "documents_stored": sum(r["documents_stored"] for r in rows),
            "companies": rows})
    return paging.envelope(items, total)


@router.patch("/companies/{company_id}/storage-limit")
def patch_storage_limit(company_id: uuid.UUID, body: StorageLimitIn,
                        actor: suspension.Actor = Actor,
                        companies=Depends(get_company_repo),
                        settings=Depends(get_platform_settings_repo),
                        audit=Depends(get_platform_audit_repo),
                        work=Depends(get_tenant_work)):
    company = _checked(storage_quota.set_company_limit, companies=companies,
                       audit=audit, company_id=company_id, mode=body.mode,
                       limit_bytes=body.limit_bytes, reason=body.reason,
                       actor=actor)
    current = storage_quota.read_settings(settings)
    row = _storage_row(company.org_id, company.id, work=work,
                       companies=companies, current=current)
    limit = row["effective_limit_bytes"]
    return {**row, "over_limit": limit is not None
            and row["used_bytes"] > limit}
