"""Plan 0023 BE-A9 (AC2a) — a suspended path org is refused whichever org is
active, and a platform admin whose orgs are all suspended still gets in.
Fixtures F-M and F-N."""
from __future__ import annotations

import uuid

from _admin_helpers import committed, make_org, new_client, person, sign_in
from app.adapters.persistence import repositories as repo

SUSPENDED = {"code": "org_suspended",
             "message": "Access to O1 has been suspended. Contact support."}


def _suspend_org(engine, org_id):
    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(org_id), by=None,
                                   reason="unpaid bill")


def _make_admin(engine, user_id):
    with committed(engine) as s:
        repo.SqlUserRepo(s).set_platform_admin(uuid.UUID(user_id), True)


def _org_calls(org_id):
    base = f"/api/v1/orgs/{org_id}"
    ghost = str(uuid.uuid4())
    return [
        ("POST", f"{base}/companies", {"name": "Another Co",
                                       "state_code": "27"}),
        ("GET", f"{base}/invitations", None),
        ("POST", f"{base}/invitations", {
            "email": "new@x.com",
            "grants": [{"company_id": None, "role": "accountant"}]}),
        ("POST", f"{base}/invitations/{ghost}/resend", None),
        ("GET", f"{base}/users", None),
        ("PATCH", f"{base}/users", {"membership_id": ghost,
                                    "action": "revoke"}),
        ("GET", f"{base}/retention", None),
        ("POST", f"{base}/retention/preview", {"years": 10}),
        ("PATCH", f"{base}/retention", {"years": 10}),
    ]


def test_path_org_suspension_is_enforced(client, engine):             # F-M
    admin, admin_id = person(client, "a1@x.com")
    _make_admin(engine, admin_id)
    member, u2 = person(client, "u2@x.com")
    o1, _ = make_org(engine, "O1", uuid.UUID(u2))
    o2, _ = make_org(engine, "O2", uuid.UUID(u2))
    r = member.post("/api/v1/session/active-org", json={"org_id": o2})
    assert r.status_code == 200
    _suspend_org(engine, o1)

    for method, url, body in _org_calls(o1):
        r = member.request(method, url, json=body)
        assert r.status_code == 403, (method, url, r.text)
        assert r.json()["detail"] == SUSPENDED, (method, url)
    for method, url, body in _org_calls(o2):
        r = member.request(method, url, json=body)
        # the made-up invitation / membership ids are 404s; nothing is a 403
        assert r.status_code in (200, 201, 404), (method, url, r.text)

    assert admin.get(f"/api/v1/admin/orgs/{o1}").status_code == 200
    r = admin.post(f"/api/v1/admin/orgs/{o1}/reactivate", json={})
    assert r.status_code == 200, r.text
    assert member.get(f"/api/v1/orgs/{o1}/users").status_code == 200


def test_platform_admin_is_not_locked_out(client, engine):            # F-N
    _, admin_id = person(client, "a1@x.com")
    _, u3 = person(client, "u3@x.com")
    o1, _ = make_org(engine, "O1", uuid.UUID(admin_id), uuid.UUID(u3))
    _make_admin(engine, admin_id)
    _suspend_org(engine, o1)

    admin = new_client(client)
    r = sign_in(admin, "a1@x.com")
    assert r.status_code == 307
    assert r.headers["location"].endswith("/admin")
    me = admin.get("/api/v1/auth/me").json()
    assert me["user"]["is_platform_admin"] is True
    assert (me["active_org_id"], me["active_company_id"], me["orgs"]) == (
        None, None, [])
    assert admin.get("/api/v1/admin/overview").status_code == 200

    r = sign_in(new_client(client), "u3@x.com")
    assert "/login?error=org_suspended" in r.headers["location"]

    r = admin.post(f"/api/v1/admin/orgs/{o1}/reactivate", json={})
    assert r.status_code == 200, r.text
    again = new_client(client)
    r = sign_in(again, "a1@x.com")
    assert not r.headers["location"].endswith("/admin")
    assert again.get("/api/v1/auth/me").json()["active_org_id"] == o1


def test_platform_admin_without_memberships_lands_on_admin(client, engine):
    _, admin_id = person(client, "a1@x.com")
    _make_admin(engine, admin_id)
    r = sign_in(new_client(client), "a1@x.com")
    assert r.headers["location"].endswith("/admin")
