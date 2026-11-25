"""B5.1: Row-Level Security isolation on the tenant-data plane.

The decisive guarantee of ADR-0013/0018. ``test_rls_blocks_uncontexted_query``
asserts that a query with **no** tenant context returns zero rows — it passes
only because RLS is enabled + FORCED; disable RLS (drop the B1.5 migration) and
it fails. The other test shows each company sees only its own documents.
"""
from __future__ import annotations

from sqlalchemy import text

from app.adapters.persistence import repositories as repo


def _two_companies(db):
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def test_rls_scopes_documents_to_active_company(db, set_tenant):
    org_id, a, b = _two_companies(db)
    docs = repo.SqlDocumentRepo(db)
    set_tenant(org_id, a)
    docs.create(org_id=org_id, company_id=a, filename="a.pdf")
    set_tenant(org_id, b)
    docs.create(org_id=org_id, company_id=b, filename="b.pdf")

    set_tenant(org_id, a)
    assert [d.filename for d in docs.list_for_company(a)] == ["a.pdf"]
    set_tenant(org_id, b)
    assert [d.filename for d in docs.list_for_company(b)] == ["b.pdf"]


def test_rls_blocks_uncontexted_query(db, set_tenant):
    """A query with no tenant GUCs must see nothing — fails if RLS is disabled."""
    org_id, a, _b = _two_companies(db)
    docs = repo.SqlDocumentRepo(db)
    set_tenant(org_id, a)
    docs.create(org_id=org_id, company_id=a, filename="secret.pdf")

    # clear the tenant context, then read the table directly
    db.execute(text("SELECT set_config('app.current_org_id', '', true)"))
    db.execute(text("SELECT set_config('app.current_company_id', '', true)"))
    count = db.execute(text("SELECT count(*) FROM documents")).scalar()
    assert count == 0


def test_rls_write_check_blocks_wrong_company(db, set_tenant):
    """An insert for company B while scoped to A is rejected by WITH CHECK."""
    import pytest
    from sqlalchemy.exc import ProgrammingError

    org_id, a, b = _two_companies(db)
    docs = repo.SqlDocumentRepo(db)
    set_tenant(org_id, a)
    with pytest.raises((ProgrammingError, Exception)):
        # try to write a row belonging to company B while scoped to A
        docs.create(org_id=org_id, company_id=b, filename="forged.pdf")
        db.flush()
