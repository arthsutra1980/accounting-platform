"""B4: tenant-scoped invoice path — document persistence, RLS isolation, and
the active company driving classification."""
from __future__ import annotations

import uuid

from app.ports.identity_provider import ExternalIdentity
from conftest import after_extraction

GSTIN_A = "27AAAAA0000A1Z5"   # Maharashtra (27)
GSTIN_B = "29BBBBB0000B1Z5"   # Karnataka (29)


def _signin(client, sub, email):
    client.idp.identity = ExternalIdentity(google_sub=sub, email=email,
                                           name="U", email_verified=True)
    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback", params={"code": "c", "state": "test-state"})


def _org_two_companies(client):
    _signin(client, "admin", "admin@x.com")
    org_id = client.post("/api/v1/orgs", json={"name": "Firm"}).json()["org"]["id"]
    a = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Co A", "gstin": GSTIN_A}).json()["company"]["id"]
    b = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Co B", "gstin": GSTIN_B}).json()["company"]["id"]
    return org_id, a, b


def _upload(client):
    return client.post("/api/v1/extract",
                       files={"files": ("inv.pdf", b"%PDF-1.4 fake", "application/pdf")})


# --- B4.1 persistence -------------------------------------------------------
def test_extract_persists_one_company_scoped_document(client):
    org_id, a, b = _org_two_companies(client)
    # active company is B (last created); switch to A
    client.post("/api/v1/session/active-company", json={"company_id": a})
    r = _upload(client)
    assert r.status_code == 202 and len(r.json()["documents"]) == 1

    docs = client.get("/api/v1/documents").json()["documents"]
    assert len(docs) == 1
    assert docs[0]["filename"] == "inv.pdf" and docs[0]["status"] == "extracted"


# --- B4.2 RLS cross-company isolation ---------------------------------------
def test_documents_are_isolated_by_company(client):
    org_id, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    _upload(client)
    doc_id = client.get("/api/v1/documents").json()["documents"][0]["id"]

    # switch to company B: A's document is invisible (RLS)
    client.post("/api/v1/session/active-company", json={"company_id": b})
    assert client.get("/api/v1/documents").json()["documents"] == []
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404


# --- B4.3 active company drives classification ------------------------------
def test_active_company_drives_classification(client):
    org_id, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    inv_a = after_extraction(client, _upload(client))[0]["invoices"][0]
    client.post("/api/v1/session/active-company", json={"company_id": b})
    inv_b = after_extraction(client, _upload(client))[0]["invoices"][0]
    # a purchase's place of supply is the *buyer* company's state — proves the
    # request read the active company, not a process-global.
    assert inv_a["place_of_supply_code"] == "27"
    assert inv_b["place_of_supply_code"] == "29"


# --- guards -----------------------------------------------------------------
def test_extract_requires_active_company(client):
    _signin(client, "admin", "admin@x.com")
    client.post("/api/v1/orgs", json={"name": "Firm"})   # org but no company yet
    assert _upload(client).status_code == 400


def test_extract_requires_authentication(client):
    assert _upload(client).status_code == 401
