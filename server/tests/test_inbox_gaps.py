"""Plan 0008 BE5 — the inbox gaps found in the FE4 review.

* every ``GET /documents`` row carries ``party_is_new`` (one party query per
  page) and ``stale``;
* a stuck ``queued`` / ``processing`` document can be re-queued once stale,
  and the abandoned attempt can no longer settle;
* discarding a document while it is being read is safe.

Needs the test Postgres; the queue is inline unless a test holds it.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import event, func, update

from app import deps
from app.adapters.persistence import models as m
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import document_status as ds
from app.services.extraction_job import STALE_AFTER
from test_accounting_api import _create_fy
from test_async_extract import _hold, _Reader, _use
from test_bridge_route import (CLASH_GSTIN, _extractor, _items,
                               _org_two_companies, _reading)
from test_discard_requeue import _discard, _listed, _requeue, _row
from test_invoice_dedupe import _send, _setup
from test_upload_security import PDF

DOCS = "/api/v1/documents"


def _rows(client):
    r = client.get(DOCS)
    assert r.status_code == 200, r.text
    return {d["id"]: d for d in r.json()["documents"]}


def _detail(client, doc_id):
    r = client.get(f"{DOCS}/{doc_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _reads(client, *invoices):
    client.app.dependency_overrides[deps.get_extractor] = (
        lambda: _extractor(list(invoices)))


@contextmanager
def _counting(engine):
    seen = []

    def _note(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", _note)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _note)


# --- BE5.1 party_is_new on the list ------------------------------------------
def test_list_rows_carry_party_is_new_in_one_query(client, engine):
    _org, a, _b = _org_two_companies(client)     # valid GSTINs: bridgeable
    client.post("/api/v1/session/active-company", json={"company_id": a})
    _create_fy(client)
    _reads(client, _reading("Seller One"))
    known = _send(client, "known.pdf")["id"]
    _items(client, known)                      # bridging creates the party

    _reads(client, _reading("Seller One", number="INV-2"))
    old_party = _send(client, "same-party.pdf")["id"]
    _reads(client, _reading("Seller One", number="M1"),
           _reading("Brand New Co", number="M2",
                    party_gstin=CLASH_GSTIN))     # its own GSTIN: new party
    mixed = _send(client, "multi.pdf")["id"]
    _reads(client, _reading("", number="INV-3"))
    nameless = _send(client, "nameless.pdf")["id"]
    _use(client, _Reader(failures=99))
    failed = _send(client, "broken.pdf")["id"]

    rows = _rows(client)
    assert {d: rows[d]["party_is_new"] for d in rows} == {
        known: False, old_party: False, mixed: True, nameless: False,
        failed: None}
    # the same answer as the detail's per-invoice flags
    for doc in (known, old_party, mixed, nameless):
        flags = [i["party_is_new"] for i in _detail(client, doc)["invoices"]]
        assert rows[doc]["party_is_new"] == any(flags)


def test_listing_costs_the_same_queries_for_more_documents(client, engine):
    _setup(client)

    def _listing_queries():
        with _counting(engine) as seen:
            _rows(client)
        return len(seen)

    _reads(client, _reading("Party 0", number="N0"))
    _send(client, "n0.pdf")
    one = _listing_queries()
    for n in range(1, 5):
        _reads(client, _reading(f"Party {n}", number=f"N{n}"))
        _send(client, f"n{n}.pdf")
    assert len(_rows(client)) == 5
    assert _listing_queries() == one


# --- BE5.2 re-queue a stuck document -----------------------------------------
def _age(engine, org, company, document_id, by=STALE_AFTER):
    """Pretend the document was last touched ``by`` ago."""
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        s.execute(update(m.Document)
                  .where(m.Document.id == uuid.UUID(document_id))
                  .values(updated_at=func.now() - by))


def _claim(org, company, document_id):
    org, company = uuid.UUID(org), uuid.UUID(company)
    with deps.extraction_unit_of_work(org, company) as repos:
        return repos.docs.claim_extraction(uuid.UUID(document_id),
                                           company_id=company)


def _late_settle(org, company, document_id, attempt):
    """What the abandoned job does when it finally comes back."""
    with deps.extraction_unit_of_work(uuid.UUID(org),
                                      uuid.UUID(company)) as repos:
        return repos.docs.settle_extraction(
            uuid.UUID(document_id), attempt=attempt, status=ds.FAILED,
            extraction_json={"invoices": []})


def _queued(client):
    r = client.post("/api/v1/extract",
                    files={"files": ("inv.pdf", PDF, "application/pdf")})
    assert r.status_code == 202, r.text
    [doc] = r.json()["documents"]
    return doc["id"]


def test_a_fresh_processing_document_is_not_requeued(client, engine):
    org, a, _b, _reader = _setup(client)
    held = _hold(client)
    doc = _queued(client)
    assert _claim(org, a, doc) == 1

    r = _requeue(client, doc)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "still_processing" and detail["message"]
    assert 0 < detail["retry_after_seconds"] <= STALE_AFTER.total_seconds()
    assert (_rows(client)[doc]["stale"], _detail(client, doc)["stale"]) == (
        False, False)
    row = _row(engine, org, a, doc)
    assert (row.status, row.extraction_attempts) == (ds.PROCESSING, 1)
    assert len(held.jobs) == 1                    # only the upload's job

    # nearly stale: the wait shrinks
    _age(engine, org, a, doc, by=STALE_AFTER - (STALE_AFTER / 30))
    left = _requeue(client, doc).json()["detail"]["retry_after_seconds"]
    assert 0 < left <= STALE_AFTER.total_seconds() / 30 + 1


def test_a_stale_processing_document_is_requeued_and_the_old_attempt_dropped(
        client, engine):
    org, a, _b, _reader = _setup(client)
    held = _hold(client)
    doc = _queued(client)
    assert _claim(org, a, doc) == 1               # a worker takes it and hangs
    _age(engine, org, a, doc)
    assert _rows(client)[doc]["stale"] is True
    assert _detail(client, doc)["stale"] is True

    r = _requeue(client, doc)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == ds.QUEUED
    row = _row(engine, org, a, doc)
    # the attempt number is kept, not reset
    assert (row.status, row.extraction_attempts) == (ds.QUEUED, 1)
    assert _rows(client)[doc]["stale"] is False   # its clock restarted
    assert len(held.jobs) == 2
    # the hung worker comes back before the new job: nothing is written
    assert not _late_settle(org, a, doc, attempt=1)

    deps.extract_document_job(held.jobs[-1][1])   # the new job
    row = _row(engine, org, a, doc)
    assert (row.status, row.extraction_attempts) == (ds.EXTRACTED, 2)
    reading = row.extraction_json
    # ... or after it: still nothing
    assert not _late_settle(org, a, doc, attempt=1)
    row = _row(engine, org, a, doc)
    assert (row.status, row.extraction_json) == (ds.EXTRACTED, reading)


def test_a_stale_queued_document_is_requeued(client, engine):
    org, a, _b, _reader = _setup(client)
    held = _hold(client)
    doc = _queued(client)                   # its job never arrives
    r = _requeue(client, doc)
    assert r.json()["detail"]["code"] == "still_processing"
    _age(engine, org, a, doc)
    assert _requeue(client, doc).status_code == 202
    assert len(held.jobs) == 2
    deps.extract_document_job(held.jobs[-1][1])
    assert _row(engine, org, a, doc).status == ds.EXTRACTED


def test_the_stale_check_is_made_by_the_update(client, engine):
    """The route reads the row first, but the UPDATE decides: a document that
    stops being stale (its job settles) after the read is not re-queued."""
    from app.adapters.persistence import repositories as repo

    org, a, _b, _reader = _setup(client)
    _hold(client)
    doc = _queued(client)
    assert _claim(org, a, doc) == 1
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, a)
        docs = repo.SqlDocumentRepo(s)
        assert docs.requeue(uuid.UUID(doc), allowed_from=ds.REQUEUEABLE,
                            stale_after=STALE_AFTER) == 0
        assert docs.requeue(uuid.UUID(doc), allowed_from=ds.REQUEUEABLE,
                            stale_after=STALE_AFTER / 10**9) == 1
        row = docs.get(uuid.UUID(doc))
        assert (row.status, row.extraction_attempts) == (ds.QUEUED, 1)


def test_settled_documents_are_never_stale(client, engine):
    org, a, _b, _reader = _setup(client)
    doc = _send(client, "inv.pdf")["id"]
    _age(engine, org, a, doc)
    assert _rows(client)[doc]["stale"] is False
    assert _detail(client, doc)["stale"] is False
    r = _requeue(client, doc)
    assert r.status_code == 409 and ds.EXTRACTED in r.json()["detail"]


# --- BE5.3 discard during OCR ------------------------------------------------
class _DiscardingReader(_Reader):
    """Discards the document while reading it, then returns (or fails)."""

    def __init__(self, client, fail=False):
        super().__init__()
        self.client, self.fail, self.document_id = client, fail, None

    def extract(self, file_bytes, filename):
        assert _discard(self.client, self.document_id).status_code == 204
        if self.fail:
            self.reads += 1
            raise RuntimeError("the reader broke too")
        return super().extract(file_bytes, filename)


@pytest.mark.parametrize("fail", [False, True])
def test_discard_while_processing_writes_nothing(client, engine, caplog,
                                                 monkeypatch, fail):
    # alembic's logging config (run by the engine fixture) disables loggers
    # that already exist
    monkeypatch.setattr(logging.getLogger("app.services.extraction_job"),
                        "disabled", False)
    org, a, _b, _reader = _setup(client)
    held = _hold(client)
    doc = _queued(client)
    reader = _use(client, _DiscardingReader(client, fail=fail))
    reader.document_id = doc
    [(_name, payload)] = held.jobs

    with caplog.at_level(logging.INFO):
        deps.extract_document_job(payload)        # no exception, no retry
    assert reader.reads == 1
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("discarded" in r.getMessage() for r in caplog.records)
    row = _row(engine, org, a, doc)
    assert row.discarded_at is not None
    assert (row.status, row.extraction_json, row.party_gstin,
            row.invoice_number) == (ds.PROCESSING, None, None, None)
    assert _listed(client) == []
    assert len(held.jobs) == 1                    # nothing re-enqueued

    # it stays out of duplicate matching: the same invoice goes through
    client.app.dependency_overrides.pop(deps.get_task_queue)
    _use(client, _Reader())
    again = _send(client, "again.pdf")
    assert again["status"] == ds.EXTRACTED
