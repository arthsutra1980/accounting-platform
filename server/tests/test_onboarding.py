"""Integration: onboarding, invites, user management, switching (B3.2–B3.6)
plus endpoint-level authz (B2.6). Runs against test Postgres + fakeredis.
"""
from __future__ import annotations

import re
import uuid

from fastapi.testclient import TestClient

from app.ports.identity_provider import ExternalIdentity

GSTIN = "27AAAAA0000A1Z5"


def _new_client(primary):
    """A second TestClient (separate cookie jar) on the same app, sharing the
    fake IdP + recording email sender (dependency overrides are app-wide)."""
    c = TestClient(primary.app, follow_redirects=False)
    c.idp, c.emails, c.app = primary.idp, primary.emails, primary.app
    return c


def _signin(client, sub, email, name="User"):
    client.idp.identity = ExternalIdentity(
        google_sub=sub, email=email, name=name, email_verified=True)
    assert client.get("/api/v1/auth/login").status_code == 307
    assert client.get("/api/v1/auth/callback",
                      params={"code": "c", "state": "test-state"}).status_code == 307


def _token_from_last_email(client):
    return re.search(r"token=(\S+)", client.emails[-1]["text"]).group(1)


def _make_org_with_company(client, *, admin_sub="admin", admin_email="admin@x.com"):
    _signin(client, admin_sub, admin_email)
    org_id = client.post("/api/v1/orgs",
                         json={"name": "Mehra & Co", "org_type": "ca_firm"}
                         ).json()["org"]["id"]
    company_id = client.post(f"/api/v1/orgs/{org_id}/companies",
                            json={"name": "Sunrise", "gstin": GSTIN,
                                  "pan": "AAAAA0000A"}).json()["company"]["id"]
    return org_id, company_id


# --- B3.2 self-serve org + company ------------------------------------------
def test_self_serve_org_and_first_company(client):
    _signin(client, "admin", "admin@x.com")
    r = client.post("/api/v1/orgs", json={"name": "Mehra & Co", "org_type": "ca_firm"})
    assert r.status_code == 201
    org_id = r.json()["org"]["id"]
    assert r.json()["active_org_id"] == org_id

    r = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Sunrise", "gstin": GSTIN, "pan": "AAAAA0000A"})
    assert r.status_code == 201
    company = r.json()["company"]
    assert company["state_code"] == "27"            # derived from GSTIN
    assert r.json()["active_company_id"] == company["id"]

    me = client.get("/api/v1/auth/me").json()
    assert me["active_org_id"] == org_id
    assert me["active_company_id"] == company["id"]
    assert any(m["role"] == "org_admin" for m in me["memberships"])

    # duplicate GSTIN in the same org -> 409
    r = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Dup", "gstin": GSTIN})
    assert r.status_code == 409


# --- B3.3/B3.4 invite -> accept ---------------------------------------------
def test_invite_auto_accepts_on_login(client):
    org_id, company_id = _make_org_with_company(client)
    r = client.post(f"/api/v1/orgs/{org_id}/invitations",
                    json={"email": "worker@x.com",
                          "grants": [{"company_id": company_id,
                                      "role": "accountant"}]})
    assert r.status_code == 201
    assert client.emails[-1]["to"] == "worker@x.com"

    # worker signs in -> pending invite auto-accepted at callback
    _signin(client, "worker", "worker@x.com")
    me = client.get("/api/v1/auth/me").json()
    mem = [m for m in me["memberships"] if m["role"] == "accountant"]
    assert mem and mem[0]["status"] == "active"
    assert me["active_company_id"] == company_id


def test_invite_accept_via_token_when_already_logged_in(client):
    worker = _new_client(client)
    _signin(worker, "worker2", "worker2@x.com")        # logs in before any invite

    org_id, company_id = _make_org_with_company(client, admin_email="admin2@x.com")
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "worker2@x.com",
                      "grants": [{"company_id": company_id, "role": "auditor"}]})
    token = _token_from_last_email(client)

    r = worker.post("/api/v1/invitations/accept", json={"token": token})
    assert r.status_code == 200 and r.json()["switched_active_org"] is True
    me = worker.get("/api/v1/auth/me").json()
    assert any(m["role"] == "auditor" and m["status"] == "active"
               for m in me["memberships"])


def test_invite_email_mismatch_rejected(client):
    worker = _new_client(client)
    _signin(worker, "w3", "other@x.com")
    org_id, company_id = _make_org_with_company(client, admin_email="admin3@x.com")
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "intended@x.com",
                      "grants": [{"company_id": company_id, "role": "accountant"}]})
    token = _token_from_last_email(client)
    r = worker.post("/api/v1/invitations/accept", json={"token": token})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "mismatch"
    assert r.json()["detail"]["expected_email"] == "intended@x.com"


def test_duplicate_pending_invite_rejected(client):
    org_id, company_id = _make_org_with_company(client)
    grant = {"grants": [{"company_id": company_id, "role": "accountant"}],
             "email": "dup@x.com"}
    assert client.post(f"/api/v1/orgs/{org_id}/invitations", json=grant).status_code == 201
    assert client.post(f"/api/v1/orgs/{org_id}/invitations", json=grant).status_code == 409


def test_resend_rotates_token(client):
    org_id, company_id = _make_org_with_company(client)
    inv = client.post(f"/api/v1/orgs/{org_id}/invitations",
                      json={"email": "r@x.com",
                            "grants": [{"company_id": company_id,
                                        "role": "accountant"}]}).json()
    first = _token_from_last_email(client)
    r = client.post(f"/api/v1/orgs/{org_id}/invitations/{inv['id']}/resend")
    assert r.status_code == 200
    second = _token_from_last_email(client)
    assert first != second


# --- B3.5 revoke kills sessions ---------------------------------------------
def test_revoke_destroys_user_sessions(client):
    org_id, company_id = _make_org_with_company(client)
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "worker@x.com",
                      "grants": [{"company_id": company_id, "role": "accountant"}]})
    worker = _new_client(client)
    _signin(worker, "wrev", "worker@x.com")            # auto-accept
    assert worker.get("/api/v1/auth/me").status_code == 200

    rows = client.get(f"/api/v1/orgs/{org_id}/users").json()["users"]
    mem_id = next(r["id"] for r in rows if r["role"] == "accountant")
    r = client.patch(f"/api/v1/orgs/{org_id}/users",
                     json={"membership_id": mem_id, "action": "revoke"})
    assert r.status_code == 200 and r.json()["revoked"] is True

    # worker's session was destroyed -> next request 401
    assert worker.get("/api/v1/auth/me").status_code == 401


# --- B3.6 switching ---------------------------------------------------------
def test_switch_active_company_and_org(client):
    _signin(client, "admin", "admin@x.com")
    org_id = client.post("/api/v1/orgs", json={"name": "O"}).json()["org"]["id"]
    a = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "A", "gstin": GSTIN}).json()["company"]["id"]
    b = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "B", "gstin": "29BBBBB0000B1Z5"}).json()["company"]["id"]

    r = client.post("/api/v1/session/active-company", json={"company_id": a})
    assert r.status_code == 200 and r.json()["active_company_id"] == a

    # a company not in the active org -> 404
    assert client.post("/api/v1/session/active-company",
                       json={"company_id": str(uuid.uuid4())}).status_code == 404
    # an org the user has no membership in -> 403
    assert client.post("/api/v1/session/active-org",
                       json={"org_id": str(uuid.uuid4())}).status_code == 403


# --- B2.6 endpoint-level authz ----------------------------------------------
def test_worker_without_permission_is_forbidden(client):
    org_id, company_id = _make_org_with_company(client)
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "worker@x.com",
                      "grants": [{"company_id": company_id, "role": "accountant"}]})
    worker = _new_client(client)
    _signin(worker, "wperm", "worker@x.com")

    # accountant cannot create companies or invite (needs org-scoped admin)
    assert worker.post(f"/api/v1/orgs/{org_id}/companies",
                       json={"name": "X", "gstin": "29CCCCC0000C1Z5"}).status_code == 403
    assert worker.post(f"/api/v1/orgs/{org_id}/invitations",
                       json={"email": "z@x.com",
                             "grants": [{"company_id": company_id,
                                         "role": "accountant"}]}).status_code == 403
