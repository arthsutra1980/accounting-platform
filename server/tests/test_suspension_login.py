"""Plan 0023 BE-A3 — login, org switching, /me and the suspension notice
(AC2), fixtures F-A (login), F-B, F-H and F-I."""
from __future__ import annotations

import time
import uuid
from urllib.parse import parse_qs, urlsplit

from _admin_helpers import committed, make_org, new_client, person, sign_in
from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.storage.signed_links import link_key, make_notice_token

NOTICE = "/api/v1/auth/suspension-notice"


def _key():
    s = deps.get_settings()
    return link_key(s.session_secret, s.blob_url_secret)


def _suspend_user(client, engine, user_id, reason="fraud report"):
    with committed(engine) as s:
        repo.SqlUserRepo(s).suspend(uuid.UUID(user_id), by=None, reason=reason)
    client.store.destroy_all_for_user(uuid.UUID(user_id))


def _suspend_org(engine, org_id, reason="unpaid bill"):
    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(org_id), by=None, reason=reason)


def _blocked(response, error):
    """Assert a refused login; return the notice token."""
    assert response.status_code == 307, response.text
    url = urlsplit(response.headers["location"])
    query = parse_qs(url.query)
    assert url.path.endswith("/login")
    assert set(query) == {"error", "notice"} and query["error"] == [error]
    assert not response.cookies.get("lf_session")
    return query["notice"][0]


def test_suspended_user_login_and_notice(client, engine):      # F-A, F-I
    c, user_id = person(client, "u1@x.com")
    make_org(engine, "O1", uuid.UUID(user_id))
    _suspend_user(client, engine, user_id)

    again = new_client(client)
    r = sign_in(again, "u1@x.com")
    token = _blocked(r, "suspended")
    assert "fraud" not in r.headers["location"]
    assert client.store.list_for_user(uuid.UUID(user_id)) == []

    r = again.get(NOTICE, params={"token": token})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body.pop("suspended_at")
    assert body == {"kind": "user", "reason": "fraud report",
                    "message": "Your access has been suspended. "
                               "Contact support."}

    with committed(engine) as s:
        repo.SqlUserRepo(s).reactivate(uuid.UUID(user_id), status="active")
    assert again.get(NOTICE, params={"token": token}).json() == {
        "kind": "user", "active": True}
    assert sign_in(again, "u1@x.com").headers["location"].find("error") == -1


def test_bad_or_old_notice_tokens_are_404(client, engine):
    c, user_id = person(client, "u1@x.com")
    _suspend_user(client, engine, user_id)
    good = make_notice_token(_key(), kind="user", target_id=uuid.UUID(user_id),
                             expires_at=int(time.time()) + 900)
    old = make_notice_token(_key(), kind="user", target_id=uuid.UUID(user_id),
                            expires_at=int(time.time()) - 1)
    gone = make_notice_token(_key(), kind="org", target_id=uuid.uuid4(),
                             expires_at=int(time.time()) + 900)
    other_key = make_notice_token(b"x" * 32, kind="user",
                                  target_id=uuid.UUID(user_id),
                                  expires_at=int(time.time()) + 900)
    payload, signature = good.split(".")
    tampered = f"{payload}.{'A' if signature[0] != 'A' else 'B'}{signature[1:]}"
    assert client.get(NOTICE, params={"token": good}).status_code == 200
    for token in (old, gone, other_key, tampered, "junk", "", None):
        params = {} if token is None else {"token": token}
        r = client.get(NOTICE, params=params)
        assert r.status_code == 404, token
        assert r.json()["detail"] == {"code": "notice_not_found"}
        assert r.headers["cache-control"] == "no-store"


def test_org_suspension_at_login_switch_and_me(client, engine):       # F-B
    c2, u2 = person(client, "u2@x.com")
    c3, u3 = person(client, "u3@x.com")
    o1, _ = make_org(engine, "O1", uuid.UUID(u2), uuid.UUID(u3))
    o2, _ = make_org(engine, "O2", uuid.UUID(u2))
    _suspend_org(engine, o1)

    again = new_client(client)
    r = sign_in(again, "u2@x.com")
    assert r.status_code == 307 and "error" not in r.headers["location"]
    me = again.get("/api/v1/auth/me").json()
    assert me["active_org_id"] == o2
    assert [o["id"] for o in me["orgs"]] == [o2]
    assert me["user"]["is_platform_admin"] is False

    r = again.post("/api/v1/session/active-org", json={"org_id": o1})
    assert r.status_code == 403
    assert r.json()["detail"] == {
        "code": "org_suspended",
        "message": "Access to O1 has been suspended. Contact support."}
    assert again.get("/api/v1/auth/me").json()["active_org_id"] == o2

    token = _blocked(sign_in(new_client(client), "u3@x.com"), "org_suspended")
    body = client.get(NOTICE, params={"token": token}).json()
    assert (body["kind"], body["org_name"], body["reason"]) == (
        "org", "O1", "unpaid bill")


def test_revoked_elsewhere_still_counts_as_all_suspended(client, engine):
    c, u = person(client, "u@x.com")
    o1, _ = make_org(engine, "O1", uuid.UUID(u))
    o2, _ = make_org(engine, "O2", uuid.UUID(u))
    with committed(engine) as s:
        mems = repo.SqlMembershipRepo(s)
        for m in mems.list_for_user_in_org(uuid.UUID(u), uuid.UUID(o2)):
            mems.set_status(m.id, "revoked")
    _suspend_org(engine, o1)
    _blocked(sign_in(new_client(client), "u@x.com"), "org_suspended")


def test_first_sign_in_of_a_suspended_invitee_stays_refused(client, engine):
    with committed(engine) as s:                                      # F-H
        users = repo.SqlUserRepo(s)
        invited = users.create(email="new@x.com", status="invited")
        disabled = users.create(email="old@x.com", status="disabled")
        users.suspend(invited.id, by=None, reason="fraud report")
    for email in ("new@x.com", "old@x.com"):
        _blocked(sign_in(new_client(client), email), "suspended")
    with committed(engine) as s:
        users = repo.SqlUserRepo(s)
        assert users.get(invited.id).status == "suspended"
        assert users.get(invited.id).google_sub == "g-new@x.com"
        assert users.get(disabled.id).status == "disabled"


def test_invitation_accept_does_not_switch_into_a_suspended_org(client,
                                                                engine):
    admin, admin_id = person(client, "boss@x.com")
    o1, c1 = make_org(engine, "O1", uuid.UUID(admin_id))
    admin.post("/api/v1/session/active-org", json={"org_id": o1})
    assert admin.post(f"/api/v1/orgs/{o1}/invitations", json={
        "email": "w@x.com",
        "grants": [{"company_id": c1, "role": "accountant"}]}).status_code == 201
    token = client.emails[-1]["text"].split("token=")[1].split()[0]
    worker = new_client(client)
    with committed(engine) as s:
        worker_id = repo.SqlUserRepo(s).get_by_email("w@x.com").id
    session = client.store.create(user_id=worker_id)
    from app.security import _session_serializer
    worker.cookies.set("lf_session", _session_serializer(
        deps.get_settings()).dumps(session.session_id))
    _suspend_org(engine, o1)
    r = worker.post("/api/v1/invitations/accept", json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json()["switched_active_org"] is False
    assert worker.get("/api/v1/auth/me").status_code == 200
