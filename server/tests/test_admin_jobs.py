"""Plan 0023 BE-B1 — the admin OCR jobs list and manual re-queue (AC5 Phase B),
fixture F-K."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from _admin_helpers import committed, make_org, person
from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.services import admin_jobs

API = "/api/v1/admin"
_ROW = {"document_id", "org_id", "org_name", "org_status", "company_id",
        "company_name", "filename", "status", "extraction_attempts",
        "updated_at", "idle_for_seconds", "last_error_code"}
_FAILED_READING = {"invoices": [{"exceptions": [
    {"code": "EXTRACTION_FAILED", "severity": "error", "message": "x"}]}]}


def _doc(engine, org_id, company_id, *, status, idle=timedelta(0),
         attempts=0, reading=None, name="a.pdf", stored=True):
    with committed(engine) as s:
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        d = repo.SqlDocumentRepo(s).create(
            org_id=uuid.UUID(org_id), company_id=uuid.UUID(company_id),
            filename=name, storage_ref="local:x" if stored else None,
            status=status, extraction_json=reading)
        s.execute(text(
            "UPDATE documents SET extraction_attempts = :a, "
            "updated_at = now() - :idle WHERE id = :id"),
            {"a": attempts, "idle": idle, "id": d.id})
        return str(d.id)


def _status(engine, org_id, company_id, document_id):
    with committed(engine) as s:
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        d = repo.SqlDocumentRepo(s).get(uuid.UUID(document_id))
        return d.status, d.extraction_attempts


class _Queue:
    def __init__(self):
        self.jobs = []

    def enqueue(self, name, payload):
        self.jobs.append(payload["document_id"])


def _world(client, engine):
    admin, admin_id = person(client, "a1@x.com")
    with committed(engine) as s:
        repo.SqlUserRepo(s).set_platform_admin(uuid.UUID(admin_id), True)
    o1, c1 = make_org(engine, "Alpha")
    o2, c2 = make_org(engine, "Beta")
    queue = _Queue()
    client.app.dependency_overrides[deps.get_task_queue] = lambda: queue
    return admin, (o1, c1), (o2, c2), queue


def _requeue(admin, document_id, org_id, company_id):
    return admin.post(f"{API}/documents/{document_id}/requeue",
                      json={"org_id": org_id, "company_id": company_id})


def test_jobs_lists_stuck_and_failed_across_tenants(client, engine):
    admin, (o1, c1), (o2, c2), _ = _world(client, engine)
    failed = _doc(engine, o1, c1, status="failed", attempts=3,
                  reading=_FAILED_READING, idle=timedelta(hours=2))
    stuck = _doc(engine, o2, c2, status="processing", attempts=1,
                 idle=timedelta(hours=5))
    _doc(engine, o1, c1, status="queued", idle=timedelta(minutes=5))  # fresh
    _doc(engine, o1, c1, status="extracted", idle=timedelta(days=1))
    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(o2), by=None, reason="unpaid")

    def ids(**params):
        r = admin.get(f"{API}/jobs", params=params)
        assert r.status_code == 200, r.text
        assert r.json()["capped"] is False
        return [row["document_id"] for row in r.json()["items"]]

    assert ids() == ids(state="all_open") == [stuck, failed]  # longest idle
    assert ids(state="stuck") == [stuck]
    assert ids(state="failed") == [failed]
    assert ids(org_id=o1) == [failed]
    assert admin.get(f"{API}/jobs?state=nope").status_code == 422

    rows = admin.get(f"{API}/jobs").json()["items"]
    assert all(set(row) == _ROW for row in rows)
    assert (rows[0]["org_status"], rows[0]["last_error_code"]) == (
        "suspended", None)
    assert rows[1]["last_error_code"] == "EXTRACTION_FAILED"
    assert rows[1]["org_name"] == "Alpha"
    assert rows[1]["company_name"] == "Alpha Co"
    assert rows[1]["idle_for_seconds"] >= 7200


def test_jobs_cap(client, engine):
    admin, (o1, c1), (o2, c2), _ = _world(client, engine)
    old = _doc(engine, o2, c2, status="failed", idle=timedelta(hours=3))
    for _ in range(2):
        _doc(engine, o1, c1, status="failed", idle=timedelta(hours=1))
    with committed(engine) as s:
        companies = repo_companies(s)
    out = admin_jobs.list_jobs(work=deps.extraction_unit_of_work,
                               companies=companies, state="failed", cap=2)
    assert out["capped"] is True
    assert len(out["items"]) == 2 and out["items"][0]["document_id"] == old


def repo_companies(session):
    from app.adapters.persistence.admin_repo import SqlAdminReadRepo
    return SqlAdminReadRepo(session).companies()


def test_requeue_resets_attempts_enqueues_and_audits(client, engine):  # F-K
    admin, (o1, c1), _, queue = _world(client, engine)
    doc = _doc(engine, o1, c1, status="failed", attempts=3,
               reading=_FAILED_READING)
    r = _requeue(admin, doc, o1, c1)
    assert r.status_code == 202, r.text
    assert r.json() == {"document_id": doc, "status": "queued",
                        "extraction_attempts": 0}
    assert _status(engine, o1, c1, doc) == ("queued", 0)
    assert queue.jobs == [doc]
    (entry,) = admin.get(f"{API}/audit?action=document.requeue").json()["items"]
    assert (entry["target_type"], entry["target_id"]) == ("document", doc)
    assert entry["before_json"] == {"status": "failed",
                                    "extraction_attempts": 3}

    stuck = _doc(engine, o1, c1, status="processing", attempts=2,
                 idle=timedelta(hours=1))
    assert _requeue(admin, stuck, o1, c1).status_code == 202
    assert _status(engine, o1, c1, stuck) == ("queued", 0)


def test_requeue_refusals(client, engine):
    admin, (o1, c1), (o2, c2), queue = _world(client, engine)
    doc = _doc(engine, o1, c1, status="failed", attempts=3)
    done = _doc(engine, o1, c1, status="extracted")
    bare = _doc(engine, o1, c1, status="failed", stored=False)

    for document in (done, bare):
        r = _requeue(admin, document, o1, c1)
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "not_requeueable"
    # a document addressed through the wrong tenant is not there
    for org_id, company_id in ((o2, c2), (o2, c1), (o1, c2)):
        r = _requeue(admin, doc, org_id, company_id)
        assert r.status_code == 404, (org_id, company_id)

    with committed(engine) as s:
        repo.SqlOrgRepo(s).suspend(uuid.UUID(o1), by=None, reason="unpaid")
    r = _requeue(admin, doc, o1, c1)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "org_suspended"
    assert _status(engine, o1, c1, doc) == ("failed", 3)
    assert queue.jobs == []
