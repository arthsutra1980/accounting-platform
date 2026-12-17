"""Plan 0007 Phase D — async /extract and the extraction job.

Needs the test Postgres. The queue is inline, so a job runs as soon as the
upload commits; ``_Held`` stands in where a test needs it not to run.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from _admin_helpers import committed
from app import deps
from app.adapters.persistence import repositories as repo
from app.domain import document_status as ds
from app.domain.config import COMPANY
from app.ports.blob_storage import BlobStorageError
from app.ports.task_queue import EXTRACT_DOCUMENT_JOB
from app.services.extraction_job import MAX_ATTEMPTS
from conftest import _FakeExtractor, after_extraction
from test_documents import _org_two_companies
from test_upload_security import PDF, _post, _rows

EXTRACT = "/api/v1/extract"


class _Held:
    """A queue that keeps jobs instead of running them."""

    def __init__(self):
        self.jobs = []

    def enqueue(self, job_name, payload):
        self.jobs.append((job_name, dict(payload)))


class _Reader(_FakeExtractor):
    """Counts reads and notes the company in force; fails the first
    ``failures`` of them."""

    def __init__(self, failures=0):
        self.failures, self.reads, self.gstins = failures, 0, []

    def extract(self, file_bytes, filename):
        self.reads += 1
        self.gstins.append(COMPANY.gstin)
        if self.reads <= self.failures:
            raise RuntimeError("secret internal detail")
        return super().extract(file_bytes, filename)


@pytest.fixture()
def tenant(client):
    org, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    return org, a, b


def _use(client, reader):
    client.app.dependency_overrides[deps.get_extractor] = lambda: reader
    return reader


def _hold(client):
    held = _Held()
    client.app.dependency_overrides[deps.get_task_queue] = lambda: held
    return held


def _send(client, data=PDF, path=EXTRACT, name="inv.pdf"):
    return _post(client, path, (name, data, "application/octet-stream"))


def _row(engine, tenant):
    (row,) = _rows(engine, tenant[0], tenant[1])
    return row


# --- the request ------------------------------------------------------------
def test_upload_is_accepted_and_queued_without_being_read(client, engine,
                                                          tenant):
    held, reader = _hold(client), _use(client, _Reader())
    r = _send(client)
    assert r.status_code == 202, r.text
    [entry] = r.json()["documents"]
    row = _row(engine, tenant)
    assert entry == {"id": str(row.id), "filename": "inv.pdf",
                     "status": "queued", "invoices": [], "duplicate": False}
    assert (row.status, row.extraction_json) == ("queued", None)
    assert held.jobs == [(EXTRACT_DOCUMENT_JOB, {
        "document_id": str(row.id), "org_id": tenant[0],
        "company_id": tenant[1], "storage_ref": row.storage_ref})]
    assert reader.reads == 0


def test_a_duplicate_returns_the_document_and_enqueues_nothing(client, tenant):
    held = _hold(client)
    [first] = _send(client).json()["documents"]
    r = _send(client, name="again.pdf")
    assert r.status_code == 202
    assert r.json()["documents"] == [{**first, "duplicate": True}]
    assert len(held.jobs) == 1
    # a repeat inside one request queues once too
    other = ("b.pdf", PDF + b" other", "application/pdf")
    entries = _post(client, EXTRACT, other, other).json()["documents"]
    assert entries[0]["id"] == entries[1]["id"]
    assert [e["duplicate"] for e in entries] == [False, True]
    assert len(held.jobs) == 2


class _FailingPut:
    def put(self, key, data, content_type):
        raise BlobStorageError("disk full")


def test_a_failed_put_leaves_no_document_and_no_job(client, engine, tenant):
    held = _hold(client)
    client.app.dependency_overrides[deps.get_blob_storage] = _FailingPut
    assert _send(client, PDF, path=EXTRACT).status_code == 503
    assert _rows(engine, tenant[0], tenant[1]) == [] and held.jobs == []


def test_the_job_is_enqueued_only_after_the_commit(client, engine, tenant):
    seen = []

    class _Peek:
        def enqueue(self, job_name, payload):
            # a separate transaction: sees only committed rows
            seen.append(_row(engine, tenant).status)

    client.app.dependency_overrides[deps.get_task_queue] = _Peek
    assert _send(client).status_code == 202
    assert seen == ["queued"]


# --- the job ----------------------------------------------------------------
@pytest.mark.parametrize("which,state", [(1, "27"), (2, "29")])
def test_inline_job_classifies_under_the_documents_company(client, tenant,
                                                           which, state):
    client.post("/api/v1/session/active-company",
                json={"company_id": tenant[which]})
    reader = _use(client, _Reader())
    [entry] = after_extraction(client, _send(client))
    assert entry["status"] == "extracted"
    [invoice] = entry["invoices"]
    assert invoice["place_of_supply_code"] == state and invoice["journal"]
    assert reader.gstins[0].startswith(state)     # the reader saw it as well


def test_running_the_job_again_changes_nothing(client, engine, tenant):
    held, reader = _hold(client), _use(client, _Reader())
    _send(client)
    [(_name, payload)] = held.jobs
    deps.extract_document_job(payload)
    first = _row(engine, tenant)
    assert (first.status, first.extraction_attempts) == ("extracted", 1)

    deps.extract_document_job(payload)
    assert reader.reads == 1
    assert _row(engine, tenant) == first


def test_a_job_naming_the_wrong_company_does_nothing(client, engine, tenant):
    held, reader = _hold(client), _use(client, _Reader())
    _send(client)
    [(_name, payload)] = held.jobs
    deps.extract_document_job({**payload, "company_id": tenant[2]})
    assert reader.reads == 0 and _row(engine, tenant).status == "queued"


# --- failure ----------------------------------------------------------------
def test_a_job_that_keeps_failing_ends_failed(client, engine, tenant):
    reader = _use(client, _Reader(failures=99))
    [entry] = after_extraction(client, _send(client))
    assert reader.reads == MAX_ATTEMPTS == 4          # one try + 3 retries
    assert entry["status"] == "failed"
    [error] = entry["invoices"][0]["exceptions"]
    assert error["code"] == "EXTRACTION_FAILED" and error["message"]
    assert "secret internal detail" not in str(entry)
    assert _row(engine, tenant).extraction_attempts == 4


def test_a_job_that_recovers_within_the_budget_is_extracted(client, tenant):
    reader = _use(client, _Reader(failures=MAX_ATTEMPTS - 1))
    [entry] = after_extraction(client, _send(client))
    assert entry["status"] == "extracted" and reader.reads == MAX_ATTEMPTS


def _claim(tenant, document_id):
    org, company = uuid.UUID(tenant[0]), uuid.UUID(tenant[1])
    with deps.extraction_unit_of_work(org, company) as repos:
        return repos.docs.claim_extraction(document_id, company_id=company)


def test_a_stale_processing_document_is_requeued(client, engine, tenant):
    held, reader = _hold(client), _use(client, _Reader())
    _send(client)
    row_id = _row(engine, tenant).id
    assert _claim(tenant, row_id) == 1            # a worker takes it and dies
    deps.get_task_queue()                          # the sweep runs inline

    # within the timeout it is left alone
    assert deps.requeue_stale_extractions() == 0
    assert _row(engine, tenant).status == "processing"

    assert deps.requeue_stale_extractions(stale_after=timedelta(0)) == 1
    row = _row(engine, tenant)
    assert (row.status, row.extraction_attempts) == ("extracted", 2)
    assert reader.reads == 1 and len(held.jobs) == 1

    # the dead worker coming back cannot overwrite the result
    org, company = uuid.UUID(tenant[0]), uuid.UUID(tenant[1])
    with deps.extraction_unit_of_work(org, company) as repos:
        assert not repos.docs.settle_extraction(row_id, attempt=1,
                                                status=ds.FAILED)
    assert _row(engine, tenant).status == "extracted"


def test_a_stale_document_out_of_attempts_is_failed(client, engine, tenant):
    _hold(client)
    _send(client)
    row_id = _row(engine, tenant).id
    org, company = uuid.UUID(tenant[0]), uuid.UUID(tenant[1])
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert _claim(tenant, row_id) == attempt
        if attempt < MAX_ATTEMPTS:
            with deps.extraction_unit_of_work(org, company) as repos:
                repos.docs.settle_extraction(row_id, attempt=attempt,
                                             status=ds.QUEUED)

    assert deps.requeue_stale_extractions(stale_after=timedelta(0)) == 0
    row = _row(engine, tenant)
    assert row.status == "failed"
    [error] = row.extraction_json["invoices"][0]["exceptions"]
    assert error["code"] == "EXTRACTION_FAILED"


# --- status machine ---------------------------------------------------------
def test_status_machine_has_the_queue_states():
    assert ds.QUEUED in ds.TRANSITIONS[ds.UPLOADED]
    assert ds.TRANSITIONS[ds.QUEUED] == {ds.PROCESSING}
    assert ds.TRANSITIONS[ds.PROCESSING] == {ds.EXTRACTED, ds.FAILED,
                                             ds.QUEUED, ds.REJECTED_DUPLICATE}
    for unready in (ds.QUEUED, ds.PROCESSING):
        with pytest.raises(ds.InvalidTransition):
            ds.after_review(unready)
        assert unready not in ds.sources_of(ds.BRIDGED)


# --- a suspended org pauses OCR (plan 0023 AC4, F-C) ------------------------
def _set_org(engine, org_id, suspended):
    with committed(engine) as s:
        orgs = repo.SqlOrgRepo(s)
        if suspended:
            orgs.suspend(uuid.UUID(org_id), by=None, reason="unpaid bill")
        else:
            orgs.reactivate(uuid.UUID(org_id))


def test_a_suspended_org_pauses_ocr_until_reactivated(client, engine, tenant):
    held, reader = _hold(client), _use(client, _Reader())
    _send(client)
    [(_name, payload)] = held.jobs
    _set_org(engine, tenant[0], True)

    deps.extract_document_job(payload)
    row = _row(engine, tenant)
    assert (row.status, row.extraction_attempts) == ("queued", 0)
    assert reader.reads == 0
    assert deps.requeue_stale_extractions(stale_after=timedelta(0)) == 0
    assert len(held.jobs) == 1

    _set_org(engine, tenant[0], False)
    # the sweep uses the inline queue, so its job runs at once
    assert deps.requeue_stale_extractions(stale_after=timedelta(0)) == 1
    assert _row(engine, tenant).status == "extracted" and reader.reads == 1
