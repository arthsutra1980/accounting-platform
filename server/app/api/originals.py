"""``GET /api/v1/originals/{token}`` — stream one stored original to the holder
of a signed, short-lived link (plan 0022 AC2, ADR-0045).

The token is the authorisation, like an R2 presigned URL: no session, no tenant
context, no database, no audit. It is issued only by the RLS-checked
``/documents/{id}/original``; the blob adapter re-checks the tenant prefix.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse, Response

from ..adapters.storage.headers import content_disposition
from ..adapters.storage.signed_links import (LinkExpired, LinkInvalid,
                                             link_key, read_token)
from ..deps import get_blob_storage, get_settings
from ..ports.blob_storage import (BlobAccessDenied, BlobNotFound,
                                  BlobNotSupported, BlobStorage,
                                  BlobStorageError)
from ..settings import Settings

_log = logging.getLogger(__name__)
_now = time.time                        # tests freeze it

router = APIRouter(prefix="/api/v1", tags=["originals"])


def _refused(code: int, name: str, message: str) -> JSONResponse:
    return JSONResponse({"detail": {"code": name, "message": message}},
                        status_code=code,
                        headers={"Cache-Control": "no-store",
                                 "Vary": "Origin"})


def _invalid() -> JSONResponse:
    return _refused(status.HTTP_403_FORBIDDEN, "link_invalid",
                    "This link isn't valid.")


@router.get("/originals/{token}", response_class=Response, responses={
    200: {"description": "The file's bytes, inline"},
    403: {"description": "``detail`` is ``{code: link_invalid, message}``"},
    404: {"description": "``detail`` is ``{code: original_missing, message}``"},
    410: {"description": "``detail`` is ``{code: link_expired, message}``"},
    503: {"description": "``detail`` is ``{code: storage_unavailable, "
                         "message}``"}})
def get_linked_original(token: str,
                        settings: Settings = Depends(get_settings),
                        blobs: BlobStorage = Depends(get_blob_storage)):
    """The original named by a signed link. No sign-in is needed: whoever holds
    the link can read the file until it expires."""
    now = _now()
    try:
        claims = read_token(
            link_key(settings.session_secret, settings.blob_url_secret),
            token, now=now)
    except LinkInvalid:
        return _invalid()
    except LinkExpired:
        return _refused(status.HTTP_410_GONE, "link_expired",
                        "This link has expired. Open the original again.")
    try:
        data = blobs.get(claims.ref, org_id=claims.org_id,
                         company_id=claims.company_id)
    except (BlobNotFound, BlobNotSupported):    # deleted, or backend switched
        return _refused(status.HTTP_404_NOT_FOUND, "original_missing",
                        "The original file is no longer here.")
    except BlobAccessDenied as exc:     # a genuine link with a foreign ref
        _log.error("a signed original link was refused by storage: %s", exc)
        return _invalid()
    except BlobStorageError as exc:
        _log.warning("a linked original could not be read: %s", exc)
        return _refused(status.HTTP_503_SERVICE_UNAVAILABLE,
                        "storage_unavailable",
                        "The original can't be opened right now. Try again in "
                        "a minute.")
    # No CSP sandbox: Chrome won't render a PDF in a sandboxed document. The
    # upload allowlist (PDF/PNG/JPEG) plus nosniff is the protection.
    # Vary: Origin on every answer: CORS headers are only added when a request
    # carries an Origin, so without it a cached <img> (no-Origin) response is
    # reused for a later cross-origin fetch, which then fails CORS (0022 V1).
    return Response(data, headers={
        "Vary": "Origin",
        "Content-Type": claims.content_type,
        "Content-Disposition": content_disposition(claims.filename),
        "Cache-Control": f"private, max-age={max(0, int(claims.expires_at - now))}",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer"})
