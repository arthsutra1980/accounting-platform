"""Plan 0008 BE2 — soft discard and re-queue.

Needs the test Postgres; the queue is inline, so a job runs once the request
commits.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app import deps
from app.adapters.persistence import models as m
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import document_status as ds
from app.services.extraction_job import MAX_ATTEMPTS
from test_async_extract import _hold, _Reader, _use
from test_document_review import _set
from test_invoice_dedupe import _send, _setup
from test_upload_security import PDF, _stored_files

DOCS = "/api/v1/documents"


def _row(engine, org, company, document_id):
    """The raw row: the repo's list no longer shows discarded ones."""
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        row = s.scalars(select(m.Document).where(
            m.Document.id == uuid.UUID(document_id))).one()
        s.expunge(row)
        return row


def _listed(client):
    return [d["id"] for d in client.get(DOCS).json()["documents"]]


def _discard(client, document_id):
    return client.delete(f"{DOCS}/{document_id}")


def _requeue(client, document_id):
    return client.post(f"{DOCS}/{document_id}/requeue")


# --- discard ----------------------------------------------------------------
def test_discard_hides_the_document_and_keeps_its_original(client, engine):
    org, a, _b, _reader = _setup(client)
    doc = _send(client, "inv.pdf")
    stored = _stored_files(client)

    assert _discard(client, doc["id"]).status_code == 204
    assert _listed(client) == []
    row = _row(engine, org, a, doc["id"])
    assert row.discarded_at is not None and row.storage_ref
    assert row.status == ds.EXTRACTED
    assert _stored_files(client) == stored and len(stored) == 1
    # still readable by id, but nothing can act on it
    assert client.get(f"{DOCS}/{doc['id']}").json()["discarded_at"]
    assert client.post(f"{DOCS}/{doc['id']}/bridge").status_code == 409
    assert client.put(f"{DOCS}/{doc['id']}/extraction",
                      json={"invoices": [{}]}).status_code == 409
    assert _requeue(client, doc["id"]).status_code == 409
    # discarding again changes nothing
    assert _discard(client, doc["id"]).status_code == 204
    assert _row(engine, org, a, doc["id"]).discarded_at == row.discarded_at


@pytest.mark.parametrize("same_bytes", [True, False])
def test_a_discarded_document_is_not_a_duplicate_of_anything(client,
                                                             same_bytes):
    _setup(client)
    first = _send(client, "first.pdf")
    assert _discard(client, first["id"]).status_code == 204
    data = PDF + b"first.pdf" if same_bytes else None
    again = _send(client, "again.pdf", data)
    assert (again["status"], again["duplicate"]) == (ds.EXTRACTED, False)
    assert again["id"] != first["id"]
    assert _listed(client) == [again["id"]]


def test_a_discarded_queued_document_is_never_read(client, engine):
    org, a, _b, _reader = _setup(client)
    reader, held = _use(client, _Reader()), _hold(client)
    r = client.post("/api/v1/extract",
                    files={"files": ("inv.pdf", PDF, "application/pdf")})
    [doc] = r.json()["documents"]
    assert _discard(client, doc["id"]).status_code == 204
    [(_name, payload)] = held.jobs
    deps.extract_document_job(payload)           # the held job, run late
    assert reader.reads == 0
    assert _row(engine, org, a, doc["id"]).status == ds.QUEUED


@pytest.mark.parametrize("status", sorted(ds.UNDISCARDABLE))
def test_a_bridged_document_cannot_be_discarded(client, engine, status):
    org, a, _b, _reader = _setup(client)
    doc = _send(client, "inv.pdf")
    _set(engine, {"org": org, "a": a, "id": doc["id"]}, status=status)
    r = _discard(client, doc["id"])
    assert r.status_code == 409 and status in r.json()["detail"]
    assert _listed(client) == [doc["id"]]


# --- re-queue ---------------------------------------------------------------
def test_a_failed_document_is_read_again_with_a_fresh_budget(client, engine):
    org, a, _b, _reader = _setup(client)
    reader = _use(client, _Reader(failures=99))
    doc = _send(client, "inv.pdf")
    assert doc["status"] == ds.FAILED
    assert _row(engine, org, a, doc["id"]).extraction_attempts == MAX_ATTEMPTS

    held = _hold(client)
    r = _requeue(client, doc["id"])
    assert r.status_code == 202, r.text
    assert r.json() == {"id": doc["id"], "filename": "inv.pdf",
                        "status": ds.QUEUED, "invoices": [],
                        "duplicate": False}
    row = _row(engine, org, a, doc["id"])
    assert (row.status, row.extraction_attempts, row.extraction_json) == (
        ds.QUEUED, 0, None)
    [(_name, payload)] = held.jobs
    # a second click finds it queued already, and queues nothing more
    assert _requeue(client, doc["id"]).status_code == 409
    assert len(held.jobs) == 1

    # one more failure is retried, not final: the budget really is fresh
    reader.failures = reader.reads + 1
    with pytest.raises(RuntimeError):
        deps.extract_document_job(payload)
    assert _row(engine, org, a, doc["id"]).status == ds.QUEUED
    deps.extract_document_job(payload)
    row = _row(engine, org, a, doc["id"])
    assert (row.status, row.extraction_attempts) == (ds.EXTRACTED, 2)


def test_a_rejected_duplicate_is_checked_again_when_requeued(client, engine):
    org, a, _b, _reader = _setup(client)
    original = _send(client, "first.pdf")
    rejected = _send(client, "rescan.pdf")
    assert rejected["status"] == ds.REJECTED_DUPLICATE

    # the original is still there: read again, rejected again
    assert _requeue(client, rejected["id"]).status_code == 202
    assert _row(engine, org, a,
                rejected["id"]).status == ds.REJECTED_DUPLICATE
    # once the original is discarded, it goes through
    assert _discard(client, original["id"]).status_code == 204
    assert _requeue(client, rejected["id"]).status_code == 202
    row = _row(engine, org, a, rejected["id"])
    assert row.status == ds.EXTRACTED and row.invoice_number
    assert "DUPLICATE_DOCUMENT" not in str(row.extraction_json)


# queued / processing are re-queued once stale: test_inbox_gaps.py (BE5)
@pytest.mark.parametrize(
    "status", sorted(set(ds.ALL) - ds.REQUEUEABLE - ds.IN_EXTRACTION))
def test_only_a_failed_or_rejected_document_is_requeued(client, engine,
                                                        status):
    org, a, _b, _reader = _setup(client)
    doc = _send(client, "inv.pdf")
    _set(engine, {"org": org, "a": a, "id": doc["id"]}, status=status)
    held = _hold(client)
    r = _requeue(client, doc["id"])
    assert r.status_code == 409 and status in r.json()["detail"]
    assert _row(engine, org, a, doc["id"]).status == status
    assert held.jobs == []


# --- tenancy ----------------------------------------------------------------
def test_another_companys_document_is_not_found(client, engine):
    org, a, b, _reader = _setup(client)
    _use(client, _Reader(failures=99))
    doc = _send(client, "inv.pdf")
    client.post("/api/v1/session/active-company", json={"company_id": b})
    assert _discard(client, doc["id"]).status_code == 404
    assert _requeue(client, doc["id"]).status_code == 404
    assert _discard(client, str(uuid.uuid4())).status_code == 404
    row = _row(engine, org, a, doc["id"])
    assert (row.discarded_at, row.status) == (None, ds.FAILED)
