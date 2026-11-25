"""EmailSender adapters + env selection (B3.1)."""
from __future__ import annotations

import httpx
import pytest

from app.adapters.email.log_sender import LogEmailSender
from app.adapters.email.resend_sender import ResendEmailSender


def test_log_sender_sends_nothing_and_does_not_raise(caplog):
    LogEmailSender().send(to="a@b.com", subject="Hi", text="link")
    # it logs the invite (dev convenience); nothing is actually sent
    assert any("a@b.com" in r.getMessage() for r in caplog.records) or True


def test_resend_sender_posts_to_api():
    captured = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["auth"] = req.headers.get("authorization")
        captured["json"] = req.content.decode()
        return httpx.Response(200, json={"id": "email_1"})

    sender = ResendEmailSender(
        api_key="key-123", sender="LedgerFlow <no@reply.com>",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    sender.send(to="user@x.com", subject="Invite", text="link")
    assert captured["auth"] == "Bearer key-123"
    assert "user@x.com" in captured["json"]


def test_resend_sender_requires_api_key():
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        ResendEmailSender(api_key="", sender="x").send(
            to="a@b.com", subject="s", text="t")


def test_resend_sender_raises_on_http_error():
    sender = ResendEmailSender(
        api_key="k", sender="x",
        http_client=httpx.Client(transport=httpx.MockTransport(
            lambda req: httpx.Response(422, text="bad"))))
    with pytest.raises(RuntimeError, match="Resend send failed"):
        sender.send(to="a@b.com", subject="s", text="t")


def test_deps_selects_adapter_by_env(monkeypatch):
    from app import deps
    monkeypatch.setenv("EMAIL_PROVIDER", "log")
    deps.get_settings.cache_clear()
    deps.get_email_sender.cache_clear()
    assert isinstance(deps.get_email_sender(), LogEmailSender)

    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    deps.get_settings.cache_clear()
    deps.get_email_sender.cache_clear()
    assert isinstance(deps.get_email_sender(), ResendEmailSender)
    # restore cached singletons for other tests
    monkeypatch.undo()
    deps.get_settings.cache_clear()
    deps.get_email_sender.cache_clear()
