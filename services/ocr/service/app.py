"""Standalone OCR service: file bytes in, pre-classify invoice readings out.

The HTTP form of ``reading.pipeline.read_file`` (ADR-0024). It only *reads*: the
accounting decisions stay on the server, which classifies what comes back (P4).

``POST /extract`` (multipart)
    ``file``           the document bytes
    ``filename``       original name; its extension picks how the file is read.
                       Optional, defaults to the file part's own name.
    ``company_gstin``  the GSTIN of the company whose document this is. The
                       reader compares it with the GSTINs on the page to tell
                       supplier from buyer, as it does in-process.
    -> ``{"invoices": [shared.models.Invoice, ...]}``

``GET /healthz``       liveness, no auth.

Every other request needs the shared secret in ``X-OCR-Service-Secret``,
matching the ``OCR_SERVICE_SECRET`` env var. With that unset, all are refused.

Run (three source roots on PYTHONPATH, see the Makefile ``dev`` target):
    uvicorn service.app:app --port 8100
"""
from __future__ import annotations

import hmac
import logging
import os

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from app.domain.config import company_config_from_fields, use_company
from reading.pipeline import read_file

SECRET_HEADER = "X-OCR-Service-Secret"

_log = logging.getLogger(__name__)

app = FastAPI(title="LedgerFlow OCR service")


def _authorised(given: str) -> bool:
    expected = os.environ.get("OCR_SERVICE_SECRET", "")
    return bool(expected) and hmac.compare_digest(
        given.encode(), expected.encode())


# A middleware rather than a route dependency: FastAPI parses the request body
# before it runs dependencies, and an unauthenticated upload must not be read.
@app.middleware("http")
async def require_secret(request: Request, call_next):
    if (request.url.path != "/healthz"
            and not _authorised(request.headers.get(SECRET_HEADER, ""))):
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


# A plain ``def`` so the blocking Vision/Gemini calls run in the threadpool.
@app.post("/extract")
def extract(file: UploadFile = File(...), filename: str = Form(""),
            company_gstin: str = Form("")) -> dict:
    name = filename or file.filename or ""
    data = file.file.read()
    # Always set, even when blank: otherwise the reader would fall back to the
    # env-seeded default company and compare the page against its GSTIN.
    with use_company(company_config_from_fields(gstin=company_gstin)):
        try:
            invoices = read_file(data, name)
        except Exception as exc:  # noqa: BLE001 - the caller reports it per file
            _log.exception("could not read an uploaded file")
            raise HTTPException(500, f"Could not read the file: {exc}") from exc
    return {"invoices": [i.model_dump() for i in invoices]}
