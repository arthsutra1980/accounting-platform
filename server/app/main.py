"""LedgerFlow v2 — core API (server) entrypoint.

Reassembles the v1 FastAPI app under the v2 structure (A6): the routes and their
behaviour are v1's, but the app now wires its dependencies through the
composition root (``deps.py``) and its routes live in ``app.api`` routers.

Two changes from v1 beyond the restructure:
- the mounted React bundle is gone — the v2 client is a separate deployable
  (Next.js), so this service is API-only;
- CORS is configured from settings (tightened from "*") because the client is
  now a different origin.

OCR runs in-process for the migration (Decision: in-process first); the extract
endpoint reads through the ``InvoiceExtractor`` port, so splitting OCR out later
is a change in ``deps.py`` alone.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .adapters.persistence import repositories as repo
from .adapters.persistence.bootstrap import ensure_seed_org_company
from .api import (accounting, admin, auth, company, documents, entries, exports, gst,
                  gst_recon,
                  invitations, masters,
                  orgs, originals, reports, retention, session_ctx, stock,
                  stock_mappings)
from .api.upload_limit import UploadSizeLimitMiddleware
from .deps import get_session_factory, get_settings

_log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Port the legacy single client into a default org + company (B1.8).

    Schema evolution is Alembic's job (``alembic upgrade head`` runs before the
    app in Docker / dev); this only seeds the default tenant on first run. It is
    best-effort: if the database is unreachable the app still starts (health
    checks, import-only tooling), and the seed is skipped when disabled for tests.
    """
    if get_settings().seed_default_org:
        try:
            session = get_session_factory()()
            with session.begin():
                ensure_seed_org_company(
                    session, repo.SqlOrgRepo(session), repo.SqlCompanyRepo(session))
            session.close()
        except Exception as exc:  # noqa: BLE001 - startup seed is best-effort
            _log.warning("startup org/company seed skipped: %s", exc)
    yield


app = FastAPI(title="LedgerFlow v2 — server", version="0.1.0", lifespan=lifespan)

_settings = get_settings()
# Added before CORS so CORS wraps it and a 413 still carries CORS headers.
app.add_middleware(UploadSizeLimitMiddleware)
app.add_middleware(admin.AdminNoStoreMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    """Liveness probe."""
    return {"status": "ok", "service": "server"}


app.include_router(auth.router)
app.include_router(orgs.router)
app.include_router(invitations.router)
app.include_router(session_ctx.router)
app.include_router(documents.router)
app.include_router(originals.router)
app.include_router(exports.router)
app.include_router(accounting.router)
app.include_router(entries.router)
app.include_router(company.router)
app.include_router(retention.router)
app.include_router(masters.router)
app.include_router(stock.router)
app.include_router(stock_mappings.router)
app.include_router(reports.router)
app.include_router(gst.router)
app.include_router(gst_recon.router)
app.include_router(admin.router)
