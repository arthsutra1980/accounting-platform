"""SQLAlchemy engine, session factory, and the RLS context hook (ADR-0013/0018).

This is the persistence adapter's infrastructure: it builds the Postgres engine
and a session factory from a ``DATABASE_URL`` handed in by the composition root
(``deps.py``) — the adapter never reads the environment itself (P2).

**The RLS context hook lives here and nowhere else.** ``set_rls_context`` is the
single place that issues the ``app.current_org_id`` / ``app.current_company_id``
GUCs that Postgres Row-Level Security policies read (ADR-0013). It is called by
the request's ``tenant_context`` dependency (B2.5) right after the transaction
opens, so every tenant-data query in that request is filtered to the active
org + company. Identity-plane routes never call it (those tables are not under
tenant RLS — ADR-0018's two-plane model).

``set_config(key, value, is_local => true)`` is used instead of ``SET LOCAL``
so the value is passed as a bind parameter (no string interpolation) and is
scoped to the current transaction — it is discarded on commit/rollback, so one
pooled connection can never leak one request's tenant scope into the next.
"""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def make_engine(database_url: str) -> Engine:
    """Build the Postgres engine. ``pool_pre_ping`` drops dead connections so a
    restarted DB doesn't surface as a stale-connection error on the next query."""
    return create_engine(database_url, pool_pre_ping=True, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Session factory bound to ``engine``. ``expire_on_commit=False`` keeps
    loaded attributes readable after the request's commit (we commit at the end
    of the request in the ``get_db`` dependency)."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False,
                        future=True)


def set_rls_context(session: Session, org_id: Optional[uuid.UUID],
                    company_id: Optional[uuid.UUID]) -> None:
    """Set the per-transaction RLS GUCs for the active org + company.

    The single seam between the session layer and Postgres RLS (ADR-0013). Must
    be called inside the request's open transaction and before any tenant-data
    query. A ``None`` company (org-scoped context with no company selected yet)
    is written as the empty string; the policies use ``NULLIF(…, '')`` so that
    reads as "no company", filtering tenant-data rows to none rather than erroring.
    """
    session.execute(
        text("SELECT set_config('app.current_org_id', :v, true)"),
        {"v": "" if org_id is None else str(org_id)})
    session.execute(
        text("SELECT set_config('app.current_company_id', :v, true)"),
        {"v": "" if company_id is None else str(company_id)})


def clear_rls_context(session: Session) -> None:
    """Reset both RLS GUCs to empty for the current transaction.

    Used by identity-plane / privileged service paths that share a request's
    session but must not inherit a tenant scope.
    """
    set_rls_context(session, None, None)
