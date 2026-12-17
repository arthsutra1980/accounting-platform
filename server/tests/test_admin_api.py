"""Plan 0023 BE-A6 — the Phase A admin API (AC5): shape and status of every
route, F-E, and the actions end to end."""
from __future__ import annotations

import uuid

import pytest
from fastapi.routing import APIRoute

from _admin_helpers import committed, make_org, new_client, person, sign_in
from test_admin_jobs import _doc, _Queue
from app import deps
from app.adapters.persistence import repositories as repo

API = "/api/v1/admin"
_ORG_ROW = {"id", "name", "org_type", "status", "created_at", "company_count",
            "member_count", "suspended_at"}
_ORG_DETAIL = _ORG_ROW | {"suspension_reason", "suspended_by_email",
                          "companies", "members"}
_USER_ROW = {"id", "email", "name", "status", "is_platform_admin",
             "created_at", "org_count"}
_USER_DETAIL = _USER_ROW | {"suspended_at", "suspension_reason",
                            "suspended_by_email", "memberships",
                            "active_sessions"}


def _set_admin(engine, user_id, value=True):
    with committed(engine) as s:
        repo.SqlUserRepo(s).set_platform_admin(uuid.UUID(user_id), value)


@pytest.fixture()
def world(client, engine):
    """A1 (admin, in no org), U1 in O1, U2 in O1 and O2."""
    a, a1 = person(client, "a1@x.com")
    u1c, u1 = person(client, "u1@x.com")
    u2c, u2 = person(client, "u2@x.com")
    o1, c1 = make_org(engine, "Alpha", uuid.UUID(u1), uuid.UUID(u2))
    o2, _ = make_org(engine, "Beta", uuid.UUID(u2))
    _set_admin(engine, a1)

    class W:
        pass

    w = W()
    w.a, w.a1, w.u1c, w.u1, w.u2c, w.u2 = a, a1, u1c, u1, u2c, u2
    w.o1, w.c1, w.o2 = o1, c1, o2
    w.doc = _doc(engine, o1, c1, status="failed")
    client.app.dependency_overrides[deps.get_task_queue] = lambda: _Queue()
    return w


def _calls(w):
    """One request per route."""
    reason = {"reason": "fraud report"}
    return [
        ("GET", "overview", None),
        ("GET", "admins", None),
        ("GET", "jobs", None),
        ("POST", f"documents/{w.doc}/requeue",
         {"org_id": w.o1, "company_id": w.c1}),
        ("GET", "storage", None),
        ("GET", "settings/storage", None),
        ("PATCH", "settings/storage", {"warn_percent": 90, **reason}),
        ("PATCH", f"companies/{w.c1}/storage-limit",
         {"mode": "unlimited", **reason}),
        ("GET", "audit", None),
        ("GET", "orgs", None),
        ("GET", f"orgs/{w.o1}", None),
        ("POST", f"orgs/{w.o1}/suspend", reason),
        ("POST", f"orgs/{w.o1}/reactivate", {}),
        ("GET", "users", None),
        ("GET", f"users/{w.u1}", None),
        ("POST", f"users/{w.u1}/suspend", reason),
        ("POST", f"users/{w.u1}/reactivate", {}),
        ("POST", f"users/{w.u1}/end-sessions", None),
    ]


def test_every_route_is_listed_and_refuses_a_non_admin(world, client):   # F-E
    w = world
    routes = {(m, r.path) for r in client.app.routes
              if isinstance(r, APIRoute) and r.path.startswith(API)
              for m in r.methods}
    assert len(routes) == len(_calls(w))
    for method, path, body in _calls(w):
        r = w.u1c.request(method, f"{API}/{path}", json=body)
        assert r.status_code == 403, (method, path, r.text)
        assert r.json()["detail"] == {"code": "not_platform_admin"}
        assert r.headers["cache-control"] == "no-store"
        r = new_client(client).request(method, f"{API}/{path}", json=body)
        assert r.status_code == 401, (method, path)
        assert r.headers["cache-control"] == "no-store"
    assert w.a.get(f"{API}/audit").json()["total"] == 0


def test_every_route_answers_an_admin(world):
    w = world
    for method, path, body in _calls(w):
        r = w.a.request(method, f"{API}/{path}", json=body)
        assert r.status_code == (202 if path.endswith("/requeue") else 200), (
            method, path, r.text)
        assert r.headers["cache-control"] == "no-store"


def test_revoking_admin_takes_effect_at_once(world, engine):             # F-E
    w = world
    assert w.a.get(f"{API}/orgs").status_code == 200
    _set_admin(engine, w.a1, False)
    r = w.a.get(f"{API}/orgs")
    assert r.status_code == 403
    assert w.a.get("/api/v1/auth/me").json()["user"]["is_platform_admin"] is False


def test_overview_admins_and_me(world):
    w = world
    assert w.a.get(f"{API}/overview").json() == {
        "orgs": {"total": 2, "suspended": 0}, "companies": {"total": 2},
        "users": {"total": 3, "suspended": 0, "platform_admins": 1}}
    assert w.a.get(f"{API}/admins").json() == [
        {"id": w.a1, "email": "a1@x.com", "name": "a1"}]
    assert w.a.get("/api/v1/auth/me").json()["user"]["is_platform_admin"] is True


def test_org_list_detail_and_paging(world):
    w = world
    body = w.a.get(f"{API}/orgs").json()
    assert (body["total"], body["page"], body["page_size"]) == (2, 1, 50)
    assert [o["name"] for o in body["items"]] == ["Alpha", "Beta"]
    alpha = body["items"][0]
    assert set(alpha) == _ORG_ROW
    assert (alpha["company_count"], alpha["member_count"]) == (1, 2)
    page = w.a.get(f"{API}/orgs", params={"page": 2, "page_size": 1}).json()
    assert [o["name"] for o in page["items"]] == ["Beta"] and page["total"] == 2
    assert [o["name"] for o in w.a.get(
        f"{API}/orgs", params={"q": "LPH"}).json()["items"]] == ["Alpha"]
    assert w.a.get(f"{API}/orgs", params={"q": "%"}).json()["total"] == 0
    assert w.a.get(f"{API}/orgs",
                   params={"status": "suspended"}).json()["total"] == 0
    for params in ({"page_size": 201}, {"page": 0}, {"status": "gone"}):
        r = w.a.get(f"{API}/orgs", params=params)
        assert r.status_code == 422 and r.headers["cache-control"] == "no-store"

    detail = w.a.get(f"{API}/orgs/{w.o1}").json()
    assert set(detail) == _ORG_DETAIL
    assert set(detail["companies"][0]) == {"id", "name", "gstin", "created_at"}
    assert [m["email"] for m in detail["members"]] == ["u1@x.com", "u2@x.com"]
    assert set(detail["members"][0]) == {
        "user_id", "email", "name", "user_status", "role", "company_id",
        "membership_status"}
    assert w.a.get(f"{API}/orgs/{uuid.uuid4()}").status_code == 404


def test_user_list_and_detail(world):
    w = world
    body = w.a.get(f"{API}/users").json()
    assert [u["email"] for u in body["items"]] == ["a1@x.com", "u1@x.com",
                                                   "u2@x.com"]
    assert set(body["items"][0]) == _USER_ROW
    assert [u["org_count"] for u in body["items"]] == [0, 1, 2]
    assert w.a.get(f"{API}/users", params={"q": "U2"}).json()["total"] == 1

    detail = w.a.get(f"{API}/users/{w.u2}").json()
    assert set(detail) == _USER_DETAIL
    assert detail["active_sessions"] == 1
    assert [(m["org_name"], m["org_status"], m["company_name"])
            for m in detail["memberships"]] == [("Alpha", "active", None),
                                                ("Beta", "active", None)]
    assert set(detail["memberships"][0]) == {
        "org_id", "org_name", "org_status", "role", "company_id",
        "company_name", "status"}
    assert w.a.get(f"{API}/users/{uuid.uuid4()}").status_code == 404


def test_suspend_and_reactivate_a_user(world, client):              # F-A, F-F
    w = world
    r = w.a.post(f"{API}/users/{w.u1}/suspend",
                 json={"reason": "fraud report"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["status"], body["suspension_reason"],
            body["suspended_by_email"], body["active_sessions"]) == (
        "suspended", "fraud report", "a1@x.com", 0)
    # the session is gone: the very next request is refused
    assert w.u1c.get("/api/v1/documents").status_code == 401
    again = new_client(client)
    assert "error=suspended" in sign_in(again, "u1@x.com").headers["location"]
    assert w.a.get(f"{API}/users",
                   params={"status": "suspended"}).json()["total"] == 1

    log = w.a.get(f"{API}/audit").json()
    assert log["total"] == 1
    row = log["items"][0]
    assert set(row) == {"id", "created_at", "actor_user_id", "actor_label",
                        "action", "target_type", "target_id", "reason",
                        "before_json", "after_json"}
    assert (row["action"], row["actor_user_id"], row["target_id"],
            row["reason"]) == ("user.suspend", w.a1, w.u1, "fraud report")

    r = w.a.post(f"{API}/users/{w.u1}/reactivate")          # no body at all
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert sign_in(again, "u1@x.com").status_code == 307
    assert again.get("/api/v1/auth/me").json()["active_org_id"] == w.o1


def test_suspend_org_and_end_sessions(world):
    w = world
    r = w.a.post(f"{API}/orgs/{w.o1}/suspend", json={"reason": "unpaid bill"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["suspended_by_email"]) == (
        "suspended", "a1@x.com")
    for c in (w.u1c, w.u2c):
        assert c.get("/api/v1/auth/me").status_code == 401
    assert w.a.get(f"{API}/overview").json()["orgs"]["suspended"] == 1
    assert w.a.post(f"{API}/orgs/{w.o1}/reactivate",
                    json={"reason": "paid"}).json()["status"] == "active"

    assert sign_in(w.u1c, "u1@x.com").status_code == 307
    r = w.a.post(f"{API}/users/{w.u1}/end-sessions")
    assert r.status_code == 200 and r.json()["active_sessions"] == 0
    assert w.u1c.get("/api/v1/auth/me").status_code == 401


def test_refusals(world, engine):
    w, a2 = world, world.u2
    _set_admin(engine, a2)
    for target, code in ((w.a1, "cannot_suspend_self"),
                         (a2, "target_is_platform_admin")):
        r = w.a.post(f"{API}/users/{target}/suspend",
                     json={"reason": "fraud report"})          # F-D
        assert r.status_code == 409 and r.json()["detail"]["code"] == code
    r = w.a.post(f"{API}/users/{w.u1}/reactivate", json={})
    assert r.json()["detail"]["code"] == "not_suspended"
    for body in ({"reason": "no"}, {}, None):
        r = w.a.post(f"{API}/users/{w.u1}/suspend", json=body)
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["code"] == "invalid_reason"
    for path in (f"users/{uuid.uuid4()}/suspend",
                 f"orgs/{uuid.uuid4()}/suspend",
                 f"users/{uuid.uuid4()}/end-sessions"):
        assert w.a.post(f"{API}/{path}",
                        json={"reason": "fraud report"}).status_code == 404
    assert w.a.get(f"{API}/audit").json()["total"] == 0


def test_audit_filters(world):
    w = world
    w.a.post(f"{API}/users/{w.u1}/suspend", json={"reason": "fraud report"})
    w.a.post(f"{API}/orgs/{w.o2}/suspend", json={"reason": "unpaid bill"})
    items = w.a.get(f"{API}/audit").json()["items"]
    assert [i["action"] for i in items] == ["org.suspend", "user.suspend"]

    def total(**params):
        r = w.a.get(f"{API}/audit", params=params)
        assert r.status_code == 200, r.text
        return r.json()["total"]

    assert total(target_type="org", target_id=w.o2) == 1
    assert total(actor_user_id=w.a1) == 2
    assert total(actor_user_id=w.u1) == 0
    assert total(action="user.suspend") == 1
    newest, oldest = items[0]["created_at"], items[1]["created_at"]
    assert total(**{"from": newest}) == 1
    assert total(to=oldest) == 1
    assert total(**{"from": oldest, "to": newest}) == 2
