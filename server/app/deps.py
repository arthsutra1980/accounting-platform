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

from functools import lru_cache
from typing import Iterator

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from fastapi import Depends

from .adapters.extraction.in_process import InProcessExtractor
from .adapters.persistence import repositories as repo
from .adapters.persistence.db import make_engine, make_session_factory
from .ports.company_repo import CompanyRepo
from .ports.document_repo import DocumentRepo
from .ports.invitation_repo import InvitationRepo
from .ports.invoice_extractor import InvoiceExtractor
from .ports.membership_repo import MembershipRepo
from .ports.org_repo import OrgRepo
from .ports.user_repo import UserRepo
from .settings import Settings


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
    session = get_session_factory()()
    try:
        with session.begin():
            yield session
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Repository adapters (ADR-0013/0016). Each is bound to the request's DB session
# (``get_db``), so a repo instance lives for one request/transaction — not a
# process singleton like the old SQLite client store. The SQLite
# ``ClientRepository`` is retired (B1.8); ``CompanyRepo`` supersedes it.
# ---------------------------------------------------------------------------
def get_user_repo(db=Depends(get_db)) -> UserRepo:
    return repo.SqlUserRepo(db)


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


@lru_cache
def get_extractor() -> InvoiceExtractor:
    """The invoice extractor, selected by ``OCR_MODE`` (ADR-0004).

    "in_process" (the Phase-0 default, Decision: in-process first) runs the OCR
    reading pipeline inside this server. "http" would call a split-out OCR
    service at ``ocr_service_url`` — that adapter arrives when the service is
    actually split (post-migration), so it raises a clear error until then
    rather than pretend to exist."""
    mode = get_settings().ocr_mode
    if mode == "in_process":
        return InProcessExtractor()
    raise NotImplementedError(
        f"OCR_MODE={mode!r} is not available yet; the only Phase-0 extractor is "
        f"'in_process'. The HTTP extractor lands when the OCR service is split out.")
