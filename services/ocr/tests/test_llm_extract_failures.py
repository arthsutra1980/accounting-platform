"""How the Gemini reader takes a failed call: retry and flag one invoice, or turn
itself off for the process. No network: the client is faked."""
from __future__ import annotations

import pytest

from reading import llm_extract

BILLING_403 = ("403 PERMISSION_DENIED. {'error': {'code': 403, 'message': "
               "'Access requires an eligible paid billing account in a "
               "supported region, subject to our terms and policies.', "
               "'status': 'PERMISSION_DENIED'}}")


class _FakeClient:
    def __init__(self, error: str):
        self.calls = 0
        self.error = error
        self.models = self

    def generate_content(self, **_):
        self.calls += 1
        raise RuntimeError(self.error)


@pytest.fixture
def fake(monkeypatch):
    def install(error: str) -> _FakeClient:
        client = _FakeClient(error)
        monkeypatch.setattr(llm_extract, "_client", lambda: client)
        monkeypatch.setattr(llm_extract, "_ENABLED", True)
        monkeypatch.setattr(llm_extract, "_DISABLED_REASON", "")
        monkeypatch.setattr(llm_extract, "_consecutive", 0)
        monkeypatch.setattr(llm_extract.time, "sleep", lambda _s: None)
        return client
    return install


def test_billing_403_is_retried_and_leaves_the_reader_on(fake):
    client = fake(BILLING_403)
    assert llm_extract.read_invoice([], "ocr text") is None
    assert client.calls == llm_extract._RETRIES
    # Still expected: the pipeline flags this invoice LLM_READ_UNAVAILABLE
    # and the next invoice gets its own try.
    assert llm_extract.available() and llm_extract.expected()


def test_a_real_permission_error_still_turns_the_reader_off(fake):
    client = fake("403 PERMISSION_DENIED. Permission "
                  "'aiplatform.endpoints.predict' denied on resource")
    assert llm_extract.read_invoice([], "ocr text") is None
    assert client.calls == 1
    assert not llm_extract.available()
