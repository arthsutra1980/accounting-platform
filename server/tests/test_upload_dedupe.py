"""Plan 0005 D1.3.1 — one file, one document per company."""
from __future__ import annotations

import hashlib
import threading
import uuid

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import upload_types
from app.services import document_storage
from conftest import _FakeExtractor
from test_documents import _org_two_companies
from test_upload_security import PDF, PNG, _gstr2a_xlsx, _post

OTHER_PDF = b"%PDF-1.4 a different file"
EXTRACT = "/api/v1/extract"


class _Counting(_FakeExtractor):
    """Records what was read; raises for the next ``failures`` reads."""

    def __init__(self, failures=0):
        self.read = []
        self.failures = failures

    def extract(self, file_bytes, filename):
        self.read.append(filename)
        if self.failures:
            self.failures -= 1
            raise RuntimeError("reader down")
        return super().extract(file_bytes, filename)


def _setup(client, **kwargs):
    org, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    reader = _Counting(**kwargs)
    client.app.dependency_overrides[deps.get_extractor] = lambda: reader
    return org, a, b, reader


def _send(client, *files, path=EXTRACT):
    """``files`` are (name, bytes) pairs; returns the response entries."""
    r = _post(client, path,
              *[(name, data, "application/pdf") for name, data in files])
    assert r.status_code == 200, r.text
    return r.json()["documents"]


def _documents(client):
    return client.get("/api/v1/documents").json()["documents"]


def _blobs(client):
    return [p for p in client.blob_root.rglob("*") if p.is_file()]


def test_the_same_file_twice_is_one_document(client):
    *_, reader = _setup(client)
    [first] = _send(client, ("inv.pdf", PDF))
    # only the bytes count, not the name they arrive under
    [again] = _send(client, ("renamed.pdf", PDF))

    assert first["duplicate"] is False and again["duplicate"] is True
    assert again == {**first, "duplicate": True}
    assert [d["id"] for d in _documents(client)] == [first["id"]]
    assert len(_blobs(client)) == 1
    assert reader.read == ["inv.pdf"]             # not read a second time


def test_a_repeat_shows_the_documents_current_status_and_reading(client):
    _setup(client)
    [first] = _send(client, ("inv.pdf", PDF))
    r = client.put(f"/api/v1/documents/{first['id']}/extraction",
                   json={"invoices": [{"invoice_number": "CHECKED-1"}]})
    assert r.status_code == 200, r.text

    [again] = _send(client, ("inv.pdf", PDF))
    assert again["id"] == first["id"] and again["status"] == "reviewed"
    assert again["invoices"][0]["invoice_number"] == "CHECKED-1"


def test_a_batch_keeps_upload_order_and_collapses_repeats(client):
    *_, reader = _setup(client)
    [old] = _send(client, ("old.pdf", PDF))

    entries = _send(client, ("new.pdf", OTHER_PDF), ("old-again.pdf", PDF),
                    ("new-again.pdf", OTHER_PDF))

    assert [e["duplicate"] for e in entries] == [False, True, True]
    assert [e["filename"] for e in entries] == ["new.pdf", "old.pdf",
                                                "new.pdf"]
    assert entries[1]["id"] == old["id"]
    assert entries[2]["id"] == entries[0]["id"] != old["id"]
    assert len(_documents(client)) == 2 and len(_blobs(client)) == 2
    assert reader.read == ["old.pdf", "new.pdf"]


def test_different_files_are_different_documents(client):
    _setup(client)
    entries = _send(client, ("a.pdf", PDF), ("b.pdf", OTHER_PDF),
                    ("c.png", PNG))
    assert not any(e["duplicate"] for e in entries)
    assert len({e["id"] for e in entries}) == 3


def test_a_failed_upload_can_be_retried(client):
    *_, reader = _setup(client, failures=1)
    [failed] = _send(client, ("inv.pdf", PDF))
    [retried] = _send(client, ("inv.pdf", PDF))
    [third] = _send(client, ("inv.pdf", PDF))

    assert failed["status"] == "failed"
    assert retried["duplicate"] is False and retried["status"] == "extracted"
    assert retried["id"] != failed["id"]
    # the good one is what later repeats point at, not the failed one
    assert third["id"] == retried["id"] and third["duplicate"] is True
    assert len(reader.read) == 2


def test_a_repeat_within_a_batch_retries_a_failed_read(client):
    _setup(client, failures=1)
    entries = _send(client, ("a.pdf", PDF), ("b.pdf", PDF), ("c.pdf", PDF))
    assert [(e["status"], e["duplicate"]) for e in entries] == [
        ("failed", False), ("extracted", False), ("extracted", True)]
    assert entries[2]["id"] == entries[1]["id"] != entries[0]["id"]
    assert len(_documents(client)) == 2


def test_two_companies_get_independent_documents(client):
    _org, a, b, reader = _setup(client)
    [in_a] = _send(client, ("a-secret-name.pdf", PDF))

    client.post("/api/v1/session/active-company", json={"company_id": b})
    [in_b] = _send(client, ("b.pdf", PDF))

    # nothing about A shows: not its id, its name, or that it has the file
    assert in_b["duplicate"] is False and in_b["id"] != in_a["id"]
    assert in_b["filename"] == "b.pdf"
    assert [d["id"] for d in _documents(client)] == [in_b["id"]]
    assert len(reader.read) == 2 and len(_blobs(client)) == 2

    [again_b] = _send(client, ("b.pdf", PDF))
    client.post("/api/v1/session/active-company", json={"company_id": a})
    [again_a] = _send(client, ("a.pdf", PDF))
    assert (again_a["id"], again_b["id"]) == (in_a["id"], in_b["id"])


def test_two_orgs_get_independent_documents(client):
    from test_accounting_api import _new_client
    from test_documents import _signin
    _setup(client)
    [mine] = _send(client, ("inv.pdf", PDF))

    other = _new_client(client)
    _signin(other, "other", "other@x.com")
    org = other.post("/api/v1/orgs", json={"name": "Rival"}).json()["org"]["id"]
    other.post(f"/api/v1/orgs/{org}/companies", json={"name": "Rival Co"})
    [theirs] = _send(other, ("inv.pdf", PDF))

    assert theirs["duplicate"] is False and theirs["id"] != mine["id"]


def test_gstr2a_imports_are_not_deduplicated(client):
    _setup(client)
    data = _gstr2a_xlsx()
    [one], [two] = (_send(client, ("2a.xlsx", data),
                          path="/api/v1/import/gstr2a") for _ in range(2))
    assert one["id"] != two["id"]
    assert one["duplicate"] is False and two["duplicate"] is False


# --- the lookup itself ------------------------------------------------------
def _row(docs, org_id, company_id, digest, **fields):
    return docs.create(org_id=org_id, company_id=company_id, filename="x.pdf",
                       content_sha256=digest, **fields)


def test_lookup_skips_failed_and_other_kinds_and_returns_the_oldest(
        db, set_tenant, seed_org_company):
    org_id, company_id = seed_org_company
    set_tenant(org_id, company_id)
    docs = repo.SqlDocumentRepo(db)
    digest = hashlib.sha256(PDF).hexdigest()
    _row(docs, org_id, company_id, digest, status="failed")
    _row(docs, org_id, company_id, digest, kind="gstr2a", status="extracted")

    def _find():
        return docs.find_by_content_for_upload(
            company_id, content_sha256=digest, kind="invoice")

    assert _find() is None
    # rows saved before D1.3 may already hold the same bytes twice
    kept = {_row(docs, org_id, company_id, digest, status=s).id
            for s in ("extracted", "bridged")}
    assert _find().id in kept and _find().id == _find().id


def test_rls_hides_another_companys_match(db, set_tenant, seed_org_company):
    from app.adapters.persistence import models as m
    org_id, company_id = seed_org_company
    other = m.Company(org_id=org_id, name="Other", gstin="", state_code="27")
    db.add(other)
    db.flush()
    digest = hashlib.sha256(PDF).hexdigest()
    set_tenant(org_id, company_id)
    docs = repo.SqlDocumentRepo(db)
    _row(docs, org_id, company_id, digest, status="extracted")

    set_tenant(org_id, other.id)
    # even asking for the first company's id finds nothing under this tenant
    for asked in (company_id, other.id):
        assert docs.find_by_content_for_upload(
            asked, content_sha256=digest, kind="invoice") is None


def test_concurrent_uploads_of_one_file_make_one_document(client, engine):
    """The second upload waits for the first to commit, then finds its row."""
    org, a, _b = _org_two_companies(client)
    org_id, company_id = uuid.UUID(org), uuid.UUID(a)
    digest = document_storage.content_digest(PDF)
    factory = make_session_factory(engine)
    second: list = []

    def _find(session):
        set_rls_context(session, org_id, company_id)
        return document_storage.find_stored_uploads(
            repo.SqlDocumentRepo(session), company_id, [digest],
            kind="invoice")

    def _second():
        with factory() as s, s.begin():
            second.append(_find(s))

    thread = threading.Thread(target=_second)
    with factory() as s, s.begin():
        assert _find(s) == {}
        made = _row(repo.SqlDocumentRepo(s), org_id, company_id, digest,
                    status="extracted",
                    content_type=upload_types.PDF.content_type)
        thread.start()
        thread.join(timeout=1.5)
        assert thread.is_alive()                 # blocked until we commit
    thread.join(timeout=30)

    assert [d.id for d in second[0].values()] == [made.id]
