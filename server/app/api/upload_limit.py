"""Cap the body of the upload routes before it is parsed (plan 0005, D0.5).

FastAPI parses the whole multipart body (spooling to disk) before a handler or
dependency runs, so a handler-level size check alone cannot stop an oversize
request from being received. This ASGI middleware refuses it on the declared
``Content-Length``, and counts the bytes as they arrive for chunked requests.
The per-file and file-count limits are applied by the handlers.
"""
from __future__ import annotations

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.deps import get_settings

UPLOAD_PATHS = frozenset({"/api/v1/extract", "/api/v1/import/gstr2a"})
# Multipart boundaries and part headers on top of the file bytes.
_MULTIPART_ALLOWANCE = 1024 * 1024
_TOO_LARGE = "Upload is too large"


class UploadSizeLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] not in UPLOAD_PATHS:
            await self.app(scope, receive, send)
            return
        limit = get_settings().max_upload_request_bytes + _MULTIPART_ALLOWANCE
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await JSONResponse({"detail": _TOO_LARGE}, status_code=413)(
                scope, receive, send)
            return
        received = 0

        async def _counted_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, _TOO_LARGE)
            return message

        await self.app(scope, _counted_receive, send)
