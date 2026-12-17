"""Plan 0023 BE-A2 — the access gate (AC2): a suspended user, or a session in a
suspended org, is refused on every route that takes a session."""
from __future__ import annotations

import re
import uuid

import pytest
from fastapi.routing import APIRoute

from _admin_helpers import committed, make_org, person
from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.storage.signed_links import link_key, read_notice_token
from app.security import _session_serializer

# routes that take no session: nothing for the gate to refuse
NO_SESSION = {
    ("GET", "/api/health"),
    ("GET", "/api/v1/auth/login"),
    ("GET", "/api/v1/auth/callback"),
    ("GET", "/api/v1/auth/suspension-notice"),
    ("POST", "/api/v1/auth/logout"),          # works on a suspended session
    ("GET", "/api/v1/originals/{token}"),     # signed link, no session
}


def _cookie_for(client, user_id, org_id=None):
    """A fresh live session for the user, set as the client's cookie."""
    session = client.store.create(
        user_id=uuid.UUID(user_id),
        active_org_id=None if org_id is None else uuid.UUID(org_id))
    settings = deps.get_settings()
    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name,
                       _session_serializer(settings).dumps(session.session_id))
    return session.session_id


def _every_route(app):
    for route in app.routes:
        if isinstance(route, APIRoute):
            url = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), route.path)
            url = url.replace("{month}", "1")
            for method in route.methods:
                if (method, route.path) not in NO_SESSION:
                    yield method, route.path, url


def _walk(client, user_id, org_id, code):
    seen = 0
    for method, path, url in _every_route(client.app):
        sid = _cookie_for(client, user_id, org_id)
        r = client.request(method, url)
        assert r.status_code == 401, (method, path, r.status_code, r.text)
        assert r.json()["detail"]["code"] == code, (method, path, r.text)
        assert client.store.get(sid) is None, (method, path)
        seen += 1
    assert seen > 60                                  # the walk is not vacuous


@pytest.mark.parametrize("status", ["suspended", "disabled"])
def test_every_session_route_refuses_a_blocked_user(client, engine, status):
    c, user_id = person(client, "u1@x.com")
    org_id, _ = make_org(engine, "O1", uuid.UUID(user_id))
    with committed(engine) as s:
        repo.SqlUserRepo(s).set_status(uuid.UUID(user_id), status)
    _walk(client, user_id, org_id, "account_suspended")


def test_every_session_route_refuses_a_suspended_org(client, engine):
    c, user_id = person(client, "u1@x.com")
    org_id, _ = make_org(engine, "O1", uuid.UUID(user_id))
    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(org_id), by=None, reason="unpaid")
    _walk(client, user_id, org_id, "org_suspended")


def test_body_and_logout_exemption(client, engine):
    c, user_id = person(client, "u1@x.com")
    with committed(engine) as s:
        repo.SqlUserRepo(s).suspend(uuid.UUID(user_id), by=None,
                                    reason="fraud report")
    r = c.get("/api/v1/documents")
    assert r.status_code == 401
    detail = r.json()["detail"]
    assert detail["message"] == ("Your access has been suspended. "
                                 "Contact support.")
    assert detail["reason"] == "fraud report"
    settings = deps.get_settings()
    kind, target = read_notice_token(
        link_key(settings.session_secret, settings.blob_url_secret),
        detail["notice"], now=0)
    assert (kind, str(target)) == ("user", user_id)
    # destroyed, so the next call is an ordinary "not signed in"
    assert c.get("/api/v1/documents").json()["detail"] == "Session expired"

    sid = _cookie_for(client, user_id)
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.store.get(sid) is None


def test_org_body_names_the_org(client, engine):
    c, user_id = person(client, "u1@x.com")
    org_id, _ = make_org(engine, "Acme", uuid.UUID(user_id))
    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(org_id), by=None, reason="unpaid")
    _cookie_for(client, user_id, org_id)
    detail = client.get("/api/v1/auth/me").json()["detail"]
    assert (detail["code"], detail["message"], detail["reason"]) == (
        "org_suspended",
        "Access to Acme has been suspended. Contact support.", "unpaid")
