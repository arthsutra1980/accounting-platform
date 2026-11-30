"""Plan 0008 BE4 — a reviewed-reading save rewrites the invoice identity and
runs the duplicate check again ("Fix & re-check").

Needs the test Postgres; the queue is inline, so uploads are read at once.
"""
from __future__ import annotations

import threading
import uuid

from sqlalchemy import text

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import document_status as ds
from app.domain.config import company_config_from_fields, use_company
from app.services import document_review
from test_invoice_dedupe import _send, _setup
from test_upload_security import _rows

GSTIN = "07AAAAA0000A1Z5"           # the fake extractor's supplier


def _put(client, doc_id, **fields):
    return client.put(f"/api/v1/documents/{doc_id}/extraction",
                      json={"invoices": [fields]})


def _identity(engine, org, company, doc_id):
    row = {str(r.id): r for r in _rows(engine, org, company)}[doc_id]
    return row.party_gstin, row.invoice_number


def test_a_save_writes_the_edited_identity(client, engine):
    org, a, _b, reader = _setup(client)
    reader.fields = {"two-bills.pdf": [{}, {"invoice_number": "INV-2"}]}
    doc = _send(client, "first.pdf")["id"]
    assert _identity(engine, org, a, doc) == (GSTIN, "INV1")

    r = _put(client, doc, invoice_number="INV-77",
             party_gstin="27BBBBB0000B1Z5")
    assert r.status_code == 200, r.text
    assert _identity(engine, org, a, doc) == ("27BBBBB0000B1Z5", "INV77")

    # a multi-invoice document has no identity, edited or not
    multi = _send(client, "two-bills.pdf")["id"]
    r = client.put(f"/api/v1/documents/{multi}/extraction",
                   json={"invoices": [{"invoice_number": "X-1"}, {}]})
    assert r.status_code == 200, r.text
    assert _identity(engine, org, a, multi) == (None, None)


def test_editing_into_a_real_duplicate_is_refused(client, engine):
    org, a, _b, reader = _setup(client)
    reader.fields = {"second.pdf": [{"invoice_number": "INV-2"}]}
    first = _send(client, "first.pdf")
    second = _send(client, "second.pdf")
    assert second["status"] == ds.EXTRACTED
    before = client.get(f"/api/v1/documents/{second['id']}").json()

    r = _put(client, second["id"], invoice_number="inv 001")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "duplicate"
    assert detail["original"] == {"id": first["id"], "filename": "first.pdf",
                                  "status": ds.EXTRACTED}
    assert "first.pdf" in detail["message"]
    # nothing changed
    assert client.get(f"/api/v1/documents/{second['id']}").json() == before
    assert _identity(engine, org, a, second["id"]) == (GSTIN, "INV2")

    # a non-colliding edit saves normally; saving the original itself is fine
    assert _put(client, second["id"], invoice_number="INV-3").status_code == 200
    assert _put(client, first["id"], party_name="Renamed").status_code == 200


def test_fix_and_recheck_moves_a_false_duplicate_to_review(client, engine):
    org, a, _b, reader = _setup(client)
    first = _send(client, "first.pdf")
    # the second bill's number was misread as the first's
    rejected = _send(client, "misread.pdf")
    assert rejected["status"] == ds.REJECTED_DUPLICATE
    url = f"/api/v1/documents/{rejected['id']}"

    # still the same invoice: stays rejected, however often it is retried
    for _ in range(2):
        r = _put(client, rejected["id"], party_name="Some Seller")
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["original"]["id"] == first["id"]
        assert client.get(url).json()["status"] == ds.REJECTED_DUPLICATE

    r = _put(client, rejected["id"], invoice_number="INV-2")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == ds.REVIEWED
    assert body["duplicate"] is None
    assert not [e for e in body["extraction"]["invoices"][0]["exceptions"]
                if e["code"] == "DUPLICATE_DOCUMENT"]
    assert _identity(engine, org, a, rejected["id"]) == (GSTIN, "INV2")
    # and it now counts: a later scan of that bill is the duplicate
    reader.fields["again.pdf"] = [{"invoice_number": "INV-2"}]
    again = _send(client, "again.pdf")
    assert again["status"] == ds.REJECTED_DUPLICATE
    assert "misread.pdf" in again["invoices"][0]["exceptions"][-1]["message"]


def test_blanking_the_identity_cannot_escape_a_duplicate(client, engine):
    """BE4.6: a rejected document needs both GSTIN and invoice no. to be
    re-checked; a NULL identity would otherwise count as clean."""
    org, a, _b, reader = _setup(client)
    _send(client, "first.pdf")
    rejected = _send(client, "misread.pdf")
    assert rejected["status"] == ds.REJECTED_DUPLICATE
    url = f"/api/v1/documents/{rejected['id']}"
    before = client.get(url).json()

    for blank in ({"party_gstin": ""}, {"invoice_number": ""},
                  {"party_gstin": "", "invoice_number": ""}):
        r = _put(client, rejected["id"], **blank)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {
            "code": "identity_required",
            "message": "Enter the supplier GSTIN and invoice number to "
                       "re-check this document."}
        assert client.get(url).json() == before        # nothing written
        assert _identity(engine, org, a, rejected["id"]) == (GSTIN, "INV1")

    # a filled, clean fix still moves it to Review
    r = _put(client, rejected["id"], invoice_number="INV-2")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == ds.REVIEWED


def test_blanking_the_identity_is_still_allowed_on_other_statuses(
        client, engine):
    org, a, _b, reader = _setup(client)
    doc = _send(client, "first.pdf")
    assert doc["status"] == ds.EXTRACTED

    r = _put(client, doc["id"], invoice_number="")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == ds.REVIEWED
    assert _identity(engine, org, a, doc["id"]) == (None, None)


def test_status_machine_allows_the_duplicate_fix():
    assert ds.REVIEWED in ds.TRANSITIONS[ds.REJECTED_DUPLICATE]
    assert ds.after_review(ds.REJECTED_DUPLICATE) == ds.REVIEWED
    assert ds.REJECTED_DUPLICATE in ds.REQUEUEABLE         # re-queue unchanged


def _company():
    return company_config_from_fields(
        name="Co", gstin="27AAAAA0000A1Z5", state_code="27", pan="",
        registration_type="Regular", address="", pincode="",
        stock_enabled=True)


def _save(session, org_id, company_id, doc_id, number):
    set_rls_context(session, org_id, company_id)
    session.execute(text("SET LOCAL lock_timeout = '20s'"))
    with use_company(_company()):
        return document_review.save_reviewed_extraction(
            repo.SqlDocumentRepo(session), uuid.UUID(doc_id),
            [{"invoice_number": number}])


def test_two_concurrent_fixes_into_one_invoice_let_exactly_one_through(
        client, engine):
    org, a, _b, reader = _setup(client)
    reader.fields = {"b.pdf": [{"invoice_number": "INV-2"}],
                     "c.pdf": [{"invoice_number": "INV-3"}]}
    b, c = _send(client, "b.pdf")["id"], _send(client, "c.pdf")["id"]
    factory = make_session_factory(engine)
    second: list = []

    def _second():
        with factory() as s, s.begin():
            try:
                second.append(_save(s, org, a, c, "INV-9"))
            except document_review.DuplicateInvoice as exc:
                second.append(exc)

    thread = threading.Thread(target=_second)
    with factory() as s, s.begin():
        first = _save(s, org, a, b, "INV-9")
        thread.start()
        thread.join(timeout=1.5)
        assert thread.is_alive()             # waits on the identity lock
    thread.join(timeout=30)

    assert first.status == ds.REVIEWED
    [refused] = second
    assert isinstance(refused, document_review.DuplicateInvoice)
    assert refused.original.id == uuid.UUID(b)
    assert _identity(engine, org, a, c) == (GSTIN, "INV3")


def test_a_save_waits_for_the_extraction_jobs_identity_lock(client, engine):
    """The job's BE1.2 check takes the same lock: a save racing a job that is
    writing the same identity waits for it, then is refused."""
    org, a, _b, reader = _setup(client)
    reader.fields = {"b.pdf": [{"invoice_number": "INV-2"}],
                     "c.pdf": [{"invoice_number": "INV-3"}]}
    b, c = _send(client, "b.pdf")["id"], _send(client, "c.pdf")["id"]
    factory = make_session_factory(engine)
    org_id, company_id = uuid.UUID(org), uuid.UUID(a)
    saved: list = []

    def _saver():
        with factory() as s, s.begin():
            try:
                saved.append(_save(s, org, a, b, "INV-9"))
            except document_review.DuplicateInvoice as exc:
                saved.append(exc)

    thread = threading.Thread(target=_saver)
    with factory() as s, s.begin():
        # what the job's _settle_read does: lock + look up, then write
        set_rls_context(s, org_id, company_id)
        docs = repo.SqlDocumentRepo(s)
        assert docs.find_by_invoice_for_extraction(
            company_id, party_gstin=GSTIN, invoice_number="INV9",
            exclude_id=uuid.UUID(c)) is None
        thread.start()
        thread.join(timeout=1.5)
        assert thread.is_alive()             # the save waits on the lock
        row = docs.get(uuid.UUID(c))
        docs.update_extraction(row.id, extraction_json=row.extraction_json,
                               status=row.status, identity=(GSTIN, "INV9"))
    thread.join(timeout=30)

    [refused] = saved
    assert isinstance(refused, document_review.DuplicateInvoice)
    assert refused.original.id == uuid.UUID(c)
    assert _identity(engine, org, a, b) == (GSTIN, "INV2")
