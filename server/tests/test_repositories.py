"""CRUD tests for the SQLAlchemy repository adapters (B1.7), against Postgres.

Each test runs in a rolled-back transaction (see conftest). The document tests
also exercise RLS: inserts must satisfy the tenant WITH CHECK, so they set the
RLS context first.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.persistence import repositories as repo
from app.ports.company_repo import DuplicateGSTIN


# --- User -------------------------------------------------------------------
def test_user_create_lookup_and_bind(db):
    users = repo.SqlUserRepo(db)
    u = users.create(email="Alice@Example.com", status="invited")
    assert u.email == "alice@example.com"        # stored lowercased
    assert u.status == "invited" and u.google_sub is None
    assert users.get(u.id).id == u.id
    assert users.get_by_email("ALICE@example.com").id == u.id
    bound = users.bind_google(u.id, google_sub="google-123", name="Alice")
    assert bound.google_sub == "google-123" and bound.status == "active"
    assert users.get_by_google_sub("google-123").id == u.id
    assert users.set_status(u.id, "disabled").status == "disabled"


# --- Organization -----------------------------------------------------------
def test_org_create_and_list_for_user(db):
    orgs = repo.SqlOrgRepo(db)
    users = repo.SqlUserRepo(db)
    mem = repo.SqlMembershipRepo(db)
    o = orgs.create(name="Mehra & Associates", org_type="ca_firm")
    assert orgs.get(o.id).name == "Mehra & Associates"
    u = users.create(email="ca@firm.com")
    # no membership yet -> not listed
    assert orgs.list_for_user(u.id) == []
    mem.create(user_id=u.id, org_id=o.id, company_id=None, role="org_admin",
               status="active")
    listed = orgs.list_for_user(u.id)
    assert [x.id for x in listed] == [o.id]


# --- Company ----------------------------------------------------------------
def test_company_create_fills_state_and_dedup(db):
    orgs = repo.SqlOrgRepo(db)
    companies = repo.SqlCompanyRepo(db)
    o = orgs.create(name="Org")
    c = companies.create(o.id, {"name": "Sunrise Electronics",
                                "gstin": "27aaaaa0000a1z5", "pan": "aaaaa0000a"})
    assert c.gstin == "27AAAAA0000A1Z5"          # upper-cased
    assert c.state_code == "27"                   # derived from GSTIN
    assert companies.find_by_gstin(o.id, "27AAAAA0000A1Z5").id == c.id
    assert companies.list_for_org(o.id)[0].id == c.id
    # duplicate GSTIN in the same org -> DuplicateGSTIN
    with pytest.raises(DuplicateGSTIN):
        companies.create(o.id, {"name": "Dup", "gstin": "27AAAAA0000A1Z5"})
    # update is allowed and persists
    upd = companies.update(c.id, {"name": "Sunrise Electronics Pvt Ltd",
                                  "gstin": c.gstin})
    assert upd.name == "Sunrise Electronics Pvt Ltd"


def test_company_same_gstin_different_orgs_ok(db):
    orgs = repo.SqlOrgRepo(db)
    companies = repo.SqlCompanyRepo(db)
    o1, o2 = orgs.create(name="O1"), orgs.create(name="O2")
    companies.create(o1.id, {"name": "A", "gstin": "27AAAAA0000A1Z5"})
    # same GSTIN under a different org is a different tenant -> allowed
    companies.create(o2.id, {"name": "B", "gstin": "27AAAAA0000A1Z5"})


# --- Membership -------------------------------------------------------------
def test_membership_lifecycle(db):
    orgs, users, mem = (repo.SqlOrgRepo(db), repo.SqlUserRepo(db),
                        repo.SqlMembershipRepo(db))
    companies = repo.SqlCompanyRepo(db)
    o = orgs.create(name="Org")
    c = companies.create(o.id, {"name": "Co", "gstin": ""})
    u = users.create(email="worker@x.com", status="invited")
    x = mem.create(user_id=u.id, org_id=o.id, company_id=c.id,
                   role="accountant", status="invited")
    assert mem.list_for_user(u.id, status="invited")[0].id == x.id
    activated = mem.activate_for_user_in_org(u.id, o.id)
    assert all(mm.status == "active" for mm in activated)
    reassigned = mem.reassign(x.id, role="auditor")
    assert reassigned.role == "auditor"
    assert mem.set_status(x.id, "revoked").status == "revoked"
    assert [mm.id for mm in mem.list_for_org(o.id)] == [x.id]


# --- Invitation -------------------------------------------------------------
def test_invitation_create_token_and_rotate(db):
    orgs, users, inv = (repo.SqlOrgRepo(db), repo.SqlUserRepo(db),
                        repo.SqlInvitationRepo(db))
    o = orgs.create(name="Org")
    admin = users.create(email="admin@x.com")
    exp = datetime.now(timezone.utc) + timedelta(days=7)
    i = inv.create(org_id=o.id, email="New@X.com",
                   grants=[{"company_id": None, "role": "accountant"}],
                   token_hash="h" * 64, expires_at=exp, invited_by=admin.id)
    assert i.email == "new@x.com" and i.status == "pending"
    assert inv.get_by_token_hash("h" * 64).id == i.id
    new_exp = datetime.now(timezone.utc) + timedelta(days=7)
    r = inv.rotate_token(i.id, token_hash="g" * 64, expires_at=new_exp)
    assert r.token_hash == "g" * 64
    assert inv.get_by_token_hash("h" * 64) is None      # old token dead
    assert inv.set_status(i.id, "accepted").status == "accepted"


# --- Document (tenant-data, under RLS) --------------------------------------
def test_document_crud_under_rls(db, seed_org_company, set_tenant):
    org_id, company_id = seed_org_company
    set_tenant(org_id, company_id)
    docs = repo.SqlDocumentRepo(db)
    d = docs.create(org_id=org_id, company_id=company_id, filename="inv1.pdf",
                    kind="invoice", status="uploaded")
    assert d.filename == "inv1.pdf"
    assert docs.get(d.id).id == d.id
    assert [x.id for x in docs.list_for_company(company_id)] == [d.id]
    upd = docs.update_extraction(d.id, extraction_json={"total": "100.00"},
                                 status="extracted")
    assert upd.status == "extracted"
    assert upd.extraction_json == {"total": "100.00"}
