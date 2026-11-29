"""HTTP ``InvoiceExtractor``: call the split-out OCR service (ADR-0024).

Selected by ``OCR_MODE=http``. Sends the file to the service's ``POST /extract``
and returns the same pre-classify ``Invoice`` readings ``InProcessExtractor``
would; classification stays with the caller.

The reader also needs the active company's GSTIN, to tell supplier from buyer.
In-process it reads that from the request-scoped ``COMPANY``; here it is sent
with the file.
"""
from __future__ import annotations

from typing import List

import httpx

from app.domain.config import COMPANY
from shared.models import Invoice

# A multi-bill scan is read page by page, with retries when the model throttles.
_TIMEOUT = httpx.Timeout(900.0, connect=10.0)


class OcrServiceError(RuntimeError):
    """The OCR service could not be reached or did not return a reading."""


class HttpExtractor:
    """``InvoiceExtractor`` backed by a remote OCR service."""

    def __init__(self, base_url: str, secret: str, *,
                 client: httpx.Client | None = None) -> None:
        self._url = base_url.rstrip("/") + "/extract"
        self._secret = secret
        self._client = client or httpx.Client(timeout=_TIMEOUT)

    def extract(self, file_bytes: bytes, filename: str) -> List[Invoice]:
        try:
            response = self._client.post(
                self._url,
                headers={"X-OCR-Service-Secret": self._secret},
                # The name travels as a form field: a multipart header cannot
                # carry every filename unchanged.
                files={"file": ("upload", file_bytes,
                                "application/octet-stream")},
                data={"filename": filename, "company_gstin": COMPANY.gstin})
        except httpx.HTTPError as exc:
            raise OcrServiceError(
                f"The OCR service could not be reached "
                f"({type(exc).__name__})") from exc
        if response.status_code != 200:
            raise OcrServiceError(
                f"The OCR service returned {response.status_code}"
                f"{_detail(response)}")
        try:
            return [Invoice.model_validate(i)
                    for i in response.json()["invoices"]]
        except (ValueError, KeyError, TypeError) as exc:
            raise OcrServiceError(
                "The OCR service returned an unreadable response") from exc


def _detail(response: httpx.Response) -> str:
    """The service's own error text, if the body carries one."""
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f": {detail}" if isinstance(detail, str) else ""
