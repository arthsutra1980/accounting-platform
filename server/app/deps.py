"""Composition root — where concrete adapters are chosen and wired to ports.

The rest of the server depends only on the *ports* (the repository ports,
``InvoiceExtractor``, and later ``SessionStore`` / ``IdentityProvider`` /
``EmailSender``); this one module knows which adapter implements each, reads the
infra config (``Settings``) that drives the choice, and hands the API layer its
dependencies through FastAPI's ``Depends``. Swapping the OCR mode, email
provider, or (one day) the database is a change here and nowhere else (P3).

Persistence is PostgreSQL (ADR-0013): ``get_engine`` / ``get_session_factory``
are process singletons; ``get_db`` opens one transaction per request and the
``get_*_repo`` factories bind each repository adapter to that request's session.
The SQLite ``ClientRepository`` is retired (B1.8), superseded by ``CompanyRepo``.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import date, timedelta
from functools import lru_cache
from typing import Any, Callable, Iterator, Mapping

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from fastapi import Depends

from .adapters.auth.google_oauth import GoogleOAuthProvider
from .adapters.email.log_sender import LogEmailSender
from .adapters.email.resend_sender import ResendEmailSender
from .adapters.extraction.http import HttpExtractor
from .adapters.extraction.in_process import InProcessExtractor
from .adapters.persistence import repositories as repo
from .adapters.persistence.admin_repo import SqlAdminReadRepo
from .adapters.persistence.gst_recon_repo import SqlGstReconRepo
from .adapters.persistence.db import (make_engine, make_session_factory,
                                      set_rls_context)
from .adapters.sessions.redis_session_store import RedisSessionStore
from .adapters.storage.local_disk import LocalDiskBlobStorage
from .adapters.storage.signed_links import link_key
from .adapters.task_queue.inline import InlineTaskQueue
from .adapters.task_queue.registry import HandlerRegistry
from .adapters.task_queue.rq_queue import RqTaskQueue, make_rq_queue
from .ports.account_group_repo import AccountGroupRepo
from .ports.admin_read_repo import AdminReadRepo
from .ports.audit_log_repo import AuditLogRepo
from .ports.blob_storage import BlobStorage
from .ports.company_repo import CompanyRepo
from .ports.document_repo import DocumentRepo
from .ports.email_sender import EmailSender
from .ports.financial_period_repo import FinancialPeriodRepo
from .ports.financial_year_repo import FinancialYearRepo
from .ports.gst_recon_repo import GstReconRepo
from .ports.identity_provider import IdentityProvider
from .ports.invitation_repo import InvitationRepo
from .ports.invoice_extractor import InvoiceExtractor
from .ports.ledger_entry_repo import LedgerEntryRepo
from .ports.ledger_repo import LedgerRepo
from .ports.numbering_repo import NumberingRepo
from .ports.membership_repo import MembershipRepo
from .ports.org_repo import OrgRepo
from .ports.party_repo import PartyRepo
from .ports.platform_audit_repo import PlatformAuditRepo
from .ports.retention_repo import RetentionRepo
from .ports.session_store import SessionStore
from .ports.stock_group_repo import StockGroupRepo
from .ports.stock_mapping_repo import StockMappingRepo
from .ports.stock_repo import StockRepo
from .ports.platform_settings_repo import PlatformSettingsRepo
from .ports.task_queue import EXTRACT_DOCUMENT_JOB, TaskQueue
from .ports.user_repo import UserRepo
from .ports.voucher_repo import VoucherRepo
from .ports.voucher_type_repo import VoucherTypeRepo
from .services import extraction_job, original_cleanup
from .services.document_storage import OnRollback
from .services.extraction_bridge import Savepoint
from .settings import Settings

_log = logging.getLogger(__name__)


@lru_cache
def get_settings() -> Settings:
    """Process-wide infra config, parsed once from the environment."""
    return Settings()


# ---------------------------------------------------------------------------
# PostgreSQL system-of-record (ADR-0013) — engine, session factory, per-request
# transaction. The engine/pool is a process-wide singleton; a Session (one DB
# transaction) is created per request by ``get_db``.
# ---------------------------------------------------------------------------
@lru_cache
def get_engine() -> Engine:
    """The Postgres engine (one connection pool per process). URL from settings
    so the adapter stays free of environment lookups (P2)."""
    return make_engine(get_settings().database_url)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    """Session factory bound to the process engine."""
    return make_session_factory(get_engine())


def get_db() -> Iterator[Session]:
    """Per-request DB session wrapped in ONE transaction.

    Opening the transaction here is deliberate: it is the unit within which the
    ``tenant_context`` dependency (B2.5) sets the RLS GUCs via
    ``db.set_rls_context``, so those settings are transaction-local and every
    tenant-data query in the request is scoped to the active org + company. The
    transaction commits when the request handler returns, or rolls back if it
    raises — a pooled connection can never carry one request's tenant scope into
    the next.
    """
    yield from transactional_session(get_session_factory())


_ROLLBACK_HOOKS = "on_rollback"
_COMMIT_HOOKS = "on_commit"


def transactional_session(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One session, one transaction. If it does not commit — the handler raised,
    or the commit itself failed — the callbacks registered through
    ``get_on_rollback`` run, undoing side effects outside the database. Once it
    has committed, the ``get_on_commit`` callbacks run; one that raises is
    logged, since the data is already saved."""
    session = factory()
    try:
        with session.begin():
            yield session
    except BaseException:
        for undo in reversed(session.info.pop(_ROLLBACK_HOOKS, [])):
            undo()
        raise
    finally:
        session.close()
    for then in session.info.pop(_COMMIT_HOOKS, []):
        try:
            then()
        except Exception:  # noqa: BLE001 - must not stop the other callbacks
            _log.exception("an after-commit callback failed")


def get_on_commit(db=Depends(get_db)) -> Callable[[Callable[[], None]], None]:
    """Register work that must only start once the request's data is committed
    (enqueuing a job that reads it)."""
    return lambda then: db.info.setdefault(_COMMIT_HOOKS, []).append(then)


def get_on_rollback(db=Depends(get_db)) -> OnRollback:
    """Register an undo callback on the request's transaction."""
    return lambda undo: db.info.setdefault(_ROLLBACK_HOOKS, []).append(undo)


def get_savepoint(db=Depends(get_db)) -> Savepoint:
    """Open a nested transaction (SAVEPOINT) inside the request's transaction."""
    return db.begin_nested


# ---------------------------------------------------------------------------
# Repository adapters (ADR-0013/0016). Each is bound to the request's DB session
# (``get_db``), so a repo instance lives for one request/transaction — not a
# process singleton like the old SQLite client store. The SQLite
# ``ClientRepository`` is retired (B1.8); ``CompanyRepo`` supersedes it.
# ---------------------------------------------------------------------------
def get_user_repo(db=Depends(get_db)) -> UserRepo:
    return repo.SqlUserRepo(db)


def get_admin_read_repo(db=Depends(get_db)) -> AdminReadRepo:
    """Cross-org identity-plane reads of the platform admin area (plan 0023)."""
    return SqlAdminReadRepo(db)


def get_platform_audit_repo(db=Depends(get_db)) -> PlatformAuditRepo:
    return repo.SqlPlatformAuditRepo(db)


def get_platform_settings_repo(db=Depends(get_db)) -> PlatformSettingsRepo:
    return repo.SqlPlatformSettingsRepo(db)


def get_org_repo(db=Depends(get_db)) -> OrgRepo:
    return repo.SqlOrgRepo(db)


def get_company_repo(db=Depends(get_db)) -> CompanyRepo:
    return repo.SqlCompanyRepo(db)


def get_membership_repo(db=Depends(get_db)) -> MembershipRepo:
    return repo.SqlMembershipRepo(db)


def get_invitation_repo(db=Depends(get_db)) -> InvitationRepo:
    return repo.SqlInvitationRepo(db)


def get_document_repo(db=Depends(get_db)) -> DocumentRepo:
    return repo.SqlDocumentRepo(db)


def get_retention_repo(db=Depends(get_db)) -> RetentionRepo:
    """Retention stamps + settings of stored originals (plan 0021)."""
    return repo.SqlRetentionRepo(db)


# Accounting engine masters-lite repos (Module 6, Phase C0). Tenant-data — each
# binds to the request's RLS-scoped session like the document repo.
def get_financial_year_repo(db=Depends(get_db)) -> FinancialYearRepo:
    return repo.SqlFinancialYearRepo(db)


# Monthly financial periods (Module 6, Phase C3). Tenant-data — same
# request-scoped RLS session. Posting resolves/locks periods through this.
def get_financial_period_repo(db=Depends(get_db)) -> FinancialPeriodRepo:
    return repo.SqlFinancialPeriodRepo(db)


def get_account_group_repo(db=Depends(get_db)) -> AccountGroupRepo:
    return repo.SqlAccountGroupRepo(db)


def get_party_repo(db=Depends(get_db)) -> PartyRepo:
    return repo.SqlPartyRepo(db)


def get_ledger_repo(db=Depends(get_db)) -> LedgerRepo:
    return repo.SqlLedgerRepo(db)


def get_voucher_type_repo(db=Depends(get_db)) -> VoucherTypeRepo:
    return repo.SqlVoucherTypeRepo(db)


# Voucher + draft lines (Module 6, Phase C1). Tenant-data — binds to the
# request's RLS-scoped session like the masters-lite repos.
def get_voucher_repo(db=Depends(get_db)) -> VoucherRepo:
    return repo.SqlVoucherRepo(db)


# Posting engine (Module 6, Phase C2): the gapless numbering counter and the
# immutable journal. Tenant-data — same request-scoped RLS session. The posting
# service (app.services.posting) composes these with the voucher/type/ledger
# repos inside the request's one transaction.
def get_numbering_repo(db=Depends(get_db)) -> NumberingRepo:
    return repo.SqlNumberingRepo(db)


def get_ledger_entry_repo(db=Depends(get_db)) -> LedgerEntryRepo:
    return repo.SqlLedgerEntryRepo(db)


# Audit trail (Module 6, Phase C4). Tenant-data — same request-scoped RLS
# session. The engine services write an audit row through this on every
# state-changing action (post / cancel / reverse / period lock+unlock / FY close).
def get_audit_log_repo(db=Depends(get_db)) -> AuditLogRepo:
    return repo.SqlAuditLogRepo(db)


def get_gst_recon_repo(db=Depends(get_db)) -> GstReconRepo:
    return SqlGstReconRepo(db)


# ---------------------------------------------------------------------------
# Session store (Redis) + identity provider (Google OAuth) — ADR-0015.
# Process singletons; request-scoped auth dependencies live in app.api.security.
# ---------------------------------------------------------------------------
@lru_cache
def get_redis():
    """Redis client (one pool per process). ``decode_responses`` so the session
    store reads str, not bytes."""
    import redis
    return redis.from_url(get_settings().redis_url, decode_responses=True)


@lru_cache
def get_session_store() -> SessionStore:
    return RedisSessionStore(get_redis(), ttl_seconds=get_settings().session_ttl)


@lru_cache
def get_identity_provider() -> IdentityProvider:
    s = get_settings()
    return GoogleOAuthProvider(
        client_id=s.google_client_id, client_secret=s.google_client_secret,
        redirect_uri=s.oauth_redirect_uri)


@lru_cache
def get_email_sender() -> EmailSender:
    """Email adapter selected by ``EMAIL_PROVIDER`` (ADR-0018). "log" (dev/test)
    prints the invite and sends nothing; "resend" (prod) posts to the Resend API.
    Dev↔prod is this one env switch, no code change."""
    s = get_settings()
    if s.email_provider == "resend":
        return ResendEmailSender(api_key=s.resend_api_key, sender=s.email_from)
    return LogEmailSender(sender=s.email_from)


@lru_cache
def get_blob_storage() -> BlobStorage:
    """Where document originals are kept, selected by ``STORAGE_BACKEND``
    (ADR-0022): "local" (default; dev / single-node disk) or "r2" (Cloudflare
    R2). ``R2_ENDPOINT`` may be left empty if ``R2_ACCOUNT_ID`` is set."""
    s = get_settings()
    if s.storage_backend == "local":
        return LocalDiskBlobStorage(
            s.storage_dir,
            link_key=link_key(s.session_secret, s.blob_url_secret))
    if s.storage_backend == "r2":
        endpoint = s.r2_endpoint or (
            f"https://{s.r2_account_id}.r2.cloudflarestorage.com"
            if s.r2_account_id else "")
        required = {
            "R2_ACCESS_KEY_ID": s.r2_access_key_id,
            "R2_SECRET_ACCESS_KEY": s.r2_secret_access_key,
            "R2_BUCKET": s.r2_bucket,
            "R2_ENDPOINT (or R2_ACCOUNT_ID)": endpoint,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(
                f"STORAGE_BACKEND='r2' needs: {', '.join(missing)}")
        # Imported here so local-disk deployments never load boto3.
        from .adapters.storage.r2 import R2BlobStorage, make_r2_client
        return R2BlobStorage(
            make_r2_client(endpoint=endpoint,
                           access_key_id=s.r2_access_key_id,
                           secret_access_key=s.r2_secret_access_key),
            s.r2_bucket)
    raise NotImplementedError(
        f"STORAGE_BACKEND={s.storage_backend!r} is not available; use 'local' "
        f"or 'r2'.")


@lru_cache
def get_extractor() -> InvoiceExtractor:
    """The invoice extractor, selected by ``OCR_MODE`` (ADR-0004).

    "in_process" (the default) runs the OCR reading pipeline inside this server.
    "http" calls the split-out OCR service at ``ocr_service_url``,
    authenticating with ``ocr_service_secret`` (ADR-0024)."""
    s = get_settings()
    if s.ocr_mode == "in_process":
        return InProcessExtractor()
    if s.ocr_mode == "http":
        required = {"OCR_SERVICE_URL": s.ocr_service_url,
                    "OCR_SERVICE_SECRET": s.ocr_service_secret}
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"OCR_MODE='http' needs: {', '.join(missing)}")
        return HttpExtractor(s.ocr_service_url, s.ocr_service_secret)
    raise NotImplementedError(
        f"OCR_MODE={s.ocr_mode!r} is not available; use 'in_process' or 'http'.")


# ---------------------------------------------------------------------------
# Background work (ADR-0023) — the job handlers and the queue that carries jobs
# to them. The worker (app.worker) dispatches through the same registry.
# ---------------------------------------------------------------------------
@contextmanager
def extraction_unit_of_work(
        org_id: uuid.UUID,
        company_id: uuid.UUID) -> Iterator[extraction_job.JobRepos]:
    """One transaction for a background job, under the tenant's RLS context."""
    with get_session_factory()() as session, session.begin():
        set_rls_context(session, org_id, company_id)
        yield extraction_job.JobRepos(repo.SqlDocumentRepo(session),
                                      repo.SqlCompanyRepo(session),
                                      repo.SqlRetentionRepo(session),
                                      repo.SqlOrgRepo(session))


def get_tenant_work() -> extraction_job.UnitOfWork:
    """``work(org_id, company_id)``: one transaction under that tenant's RLS
    context, for reads that walk tenants company by company."""
    return extraction_unit_of_work


def get_job_extractor() -> InvoiceExtractor:
    """The extractor background jobs use."""
    return get_extractor()


def extract_document_job(payload: Mapping[str, Any]) -> None:
    extraction_job.run_extraction(
        payload, work=extraction_unit_of_work,
        extractor=get_job_extractor, blobs=get_blob_storage,
        image_limits=extraction_job.ImageLimits(
            max_edge=get_settings().image_max_edge,
            min_bytes=get_settings().image_compress_min_bytes))


@lru_cache
def get_job_registry() -> HandlerRegistry:
    registry = HandlerRegistry()
    registry.register(EXTRACT_DOCUMENT_JOB, extract_document_job)
    return registry


@lru_cache
def get_queue_redis():
    """Client for the dedicated queue Redis — never the sessions ``redis_url``
    (ADR-0023). Bytes responses: RQ stores binary job data."""
    url = get_settings().queue_redis_url
    if not url:
        raise ValueError("the redis queue needs: QUEUE_REDIS_URL")
    import redis
    return redis.from_url(url)


@lru_cache
def get_task_queue() -> TaskQueue:
    """Selected by ``QUEUE``: "inline" (default) runs each job in this process;
    "redis" hands it to the worker through RQ."""
    s = get_settings()
    if s.queue == "inline":
        return InlineTaskQueue(get_job_registry())
    if s.queue == "redis":
        return RqTaskQueue(make_rq_queue(get_queue_redis()))
    raise NotImplementedError(
        f"QUEUE={s.queue!r} is not available; use 'inline' or 'redis'.")


def requeue_stale_extractions(
        stale_after: timedelta = extraction_job.STALE_AFTER) -> int:
    """Recover lost extraction jobs across the companies of active orgs
    (``app.requeue_stale``); a suspended org's work stays paused (plan 0023).
    Companies are identity-plane rows, so listing them needs no tenant."""
    with get_session_factory()() as session, session.begin():
        companies = repo.SqlCompanyRepo(session).list_in_active_orgs()
    return extraction_job.requeue_stale_extractions(
        work=extraction_unit_of_work, companies=companies,
        queue=get_task_queue(), stale_after=stale_after)


# Nightly cleanup of stored originals (plan 0021 BE5, ADR-0043).
# One run at a time across all instances: a session-level advisory lock held on
# its own connection for the whole run (fixed key, "LFOC").
CLEANUP_LOCK_KEY = 0x4C464F43


@contextmanager
def cleanup_unit_of_work(
        org_id: uuid.UUID,
        company_id: uuid.UUID) -> Iterator[original_cleanup.CleanupRepos]:
    """One transaction for the cleanup, under the tenant's RLS context."""
    with get_session_factory()() as session, session.begin():
        set_rls_context(session, org_id, company_id)
        yield original_cleanup.CleanupRepos(
            repo.SqlDocumentRepo(session), repo.SqlRetentionRepo(session),
            repo.SqlAuditLogRepo(session))


def cleanup_originals(
        *, as_of: date | None = None, dry_run: bool = False,
        stamp_only: bool = False, batch: int = original_cleanup.DEFAULT_BATCH,
        max_documents: int = original_cleanup.DEFAULT_MAX
) -> original_cleanup.CleanupSummary | None:
    """Stamp and delete expired originals across all companies
    (``app.cleanup_originals``). Companies are identity-plane rows, so listing
    them needs no tenant. None = another run holds the lock (nothing done)."""
    from sqlalchemy import text
    from .services import document_retention
    with get_engine().connect().execution_options(
            isolation_level="AUTOCOMMIT") as lock:
        if not lock.execute(text("SELECT pg_try_advisory_lock(:k)"),
                            {"k": CLEANUP_LOCK_KEY}).scalar():
            return None
        try:
            with get_session_factory()() as session, session.begin():
                companies = repo.SqlCompanyRepo(session).list_all()
            return original_cleanup.run_cleanup(
                companies=companies, work=cleanup_unit_of_work,
                blobs=get_blob_storage(),
                as_of=as_of or document_retention.today(), dry_run=dry_run,
                stamp_only=stamp_only, batch=batch,
                max_documents=max_documents)
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:k)"),
                         {"k": CLEANUP_LOCK_KEY})


# Stock core (plan 0012): items master + the append-only stock journal.
def get_stock_repo(db=Depends(get_db)) -> StockRepo:
    return repo.SqlStockRepo(db)


def get_stock_group_repo(db=Depends(get_db)) -> StockGroupRepo:
    return repo.SqlStockGroupRepo(db)


# Stock item mappings (plan 0012b): description -> item / not-stock.
def get_stock_mapping_repo(db=Depends(get_db)) -> StockMappingRepo:
    return repo.SqlStockMappingRepo(db)
