"""``HttpExtractor`` against a local OCR server.

The server is the real service app on a loopback socket, with only Cloud Vision
and Gemini stubbed, so the wire format and the parser run for real and the
result can be compared with the in-process extractor's.
"""
from __future__ import annotations

import threading
import time

import httpx
import pytest
import uvicorn

from app import deps
from app.adapters.extraction.http import HttpExtractor, OcrServiceError
from app.adapters.extraction.in_process import InProcessExtractor
from app.domain.config import company_config_from_fields, use_company
from app.settings import Settings
from reading import llm_extract, pipeline
from reading.ocr import Extraction, Page
from service import app as service

_SELLER, _BUYER = "07AAAAA0000A1Z5", "27BBBBB0000B1Z5"
_PAGE = f"""TAX INVOICE
Some Seller
GSTIN: {_SELLER}
Invoice No: INV-1
Dated: 10-Apr-2026
Buyer: Some Buyer
GSTIN: {_BUYER}
Total 118.00"""


@pytest.fixture(scope="module")
def ocr_url():
    server = uvicorn.Server(uvicorn.Config(
        service.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        assert time.time() < deadline, "the OCR server did not start"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(autouse=True)
def _stub_google(monkeypatch):
    monkeypatch.setenv("OCR_SERVICE_SECRET", "s3cret")
    monkeypatch.setattr(pipeline, "extract_text", lambda data, name: Extraction(
        [Page(_PAGE, _PAGE)], "google-vision"))
    monkeypatch.setattr(llm_extract, "_ENABLED", False)


@pytest.mark.parametrize("gstin, direction", [(_SELLER, "sale"),
                                              (_BUYER, "purchase")])
def test_matches_the_in_process_extractor(ocr_url, gstin, direction):
    # quotes and non-ASCII: the name must arrive unchanged
    name = 'bill "April" ₹.pdf'
    with use_company(company_config_from_fields(gstin=gstin)):
        local = InProcessExtractor().extract(b"bytes", name)
        remote = HttpExtractor(ocr_url + "/", "s3cret").extract(b"bytes", name)

    assert remote == local
    assert remote[0].source_file == name
    assert remote[0].direction == direction


def test_wrong_secret_raises_without_echoing_it(ocr_url):
    with pytest.raises(OcrServiceError, match="401") as excinfo:
        HttpExtractor(ocr_url, "not-the-secret").extract(b"bytes", "bill.pdf")
    assert "not-the-secret" not in str(excinfo.value)


def _extractor(handler) -> HttpExtractor:
    return HttpExtractor("http://ocr.test", "s3cret", client=httpx.Client(
        transport=httpx.MockTransport(handler)))


def _unreachable(request):
    raise httpx.ConnectError("refused", request=request)


@pytest.mark.parametrize("handler, message", [
    (_unreachable, "could not be reached"),
    (lambda r: httpx.Response(502, text="<html>bad gateway"), "returned 502"),
    (lambda r: httpx.Response(200, text="not json"), "unreadable"),
    (lambda r: httpx.Response(200, json={"nope": []}), "unreadable"),
    (lambda r: httpx.Response(200, json={"invoices": [{"items": 3}]}),
     "unreadable"),
])
def test_failures_raise_ocr_service_error(handler, message):
    with pytest.raises(OcrServiceError, match=message):
        _extractor(handler).extract(b"bytes", "bill.pdf")


def _select(monkeypatch, **settings):
    monkeypatch.setattr(deps, "get_settings", lambda: Settings(**settings))
    return deps.get_extractor.__wrapped__()      # bypass the process cache


def test_deps_selects_the_extractor_by_ocr_mode(monkeypatch):
    http = _select(monkeypatch, ocr_mode="http", ocr_service_url="http://ocr",
                   ocr_service_secret="s3cret")
    assert isinstance(http, HttpExtractor)
    assert isinstance(_select(monkeypatch, ocr_mode="in_process"),
                      InProcessExtractor)
    with pytest.raises(ValueError, match="OCR_SERVICE_SECRET"):
        _select(monkeypatch, ocr_mode="http", ocr_service_url="http://ocr",
                ocr_service_secret="")


def test_in_process_is_the_default():
    assert Settings.model_fields["ocr_mode"].default == "in_process"
