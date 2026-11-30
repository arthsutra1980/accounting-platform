"""The standalone OCR service: health, shared-secret auth and ``/extract``,
with the reader stubbed (no Vision, no Gemini)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.config import COMPANY
from service import app as service
from shared.models import Invoice

_AUTH = {"X-OCR-Service-Secret": "s3cret"}
_FILE = {"file": ("bill.pdf", b"%PDF-1.4 sample", "application/pdf")}


@pytest.fixture()
def calls(monkeypatch):
    monkeypatch.setenv("OCR_SERVICE_SECRET", "s3cret")
    seen = []

    def _read(data, filename):
        seen.append((data, filename, COMPANY.gstin))
        return [Invoice(source_file=filename, invoice_number="INV-1")]

    monkeypatch.setattr(service, "read_file", _read)
    return seen


@pytest.fixture()
def client():
    return TestClient(service.app)


def test_healthz_needs_no_secret(calls, client):
    assert client.get("/healthz").status_code == 200


def test_extract_returns_the_unclassified_reading(calls, client):
    response = client.post("/extract", headers=_AUTH, files=_FILE,
                           data={"company_gstin": "07AAAAA0000A1Z5"})

    assert response.status_code == 200
    (invoice,) = response.json()["invoices"]
    assert Invoice.model_validate(invoice).invoice_number == "INV-1"
    assert invoice["journal"] == [] and invoice["accounting_classification"] == ""
    assert calls == [(b"%PDF-1.4 sample", "bill.pdf", "07AAAAA0000A1Z5")]


def test_no_gstin_never_falls_back_to_the_default_company(calls, client):
    assert client.post("/extract", headers=_AUTH,
                       files=_FILE).status_code == 200
    assert calls[0][2] == ""


@pytest.mark.parametrize("headers", [{}, {"X-OCR-Service-Secret": "wrong"},
                                     {"X-OCR-Service-Secret": ""}])
def test_missing_or_wrong_secret_is_401(calls, client, headers):
    assert client.post("/extract", headers=headers,
                       files=_FILE).status_code == 401
    assert calls == []


def test_unconfigured_secret_refuses_everyone(calls, client, monkeypatch):
    monkeypatch.delenv("OCR_SERVICE_SECRET")
    assert client.post("/extract", headers={"X-OCR-Service-Secret": ""},
                       files=_FILE).status_code == 401


def test_reader_failure_is_a_500_with_its_reason(calls, client, monkeypatch):
    def _boom(data, filename):
        raise RuntimeError("Cloud Vision could not read the page")

    monkeypatch.setattr(service, "read_file", _boom)
    response = client.post("/extract", headers=_AUTH, files=_FILE)

    assert response.status_code == 500
    assert "Cloud Vision" in response.json()["detail"]
