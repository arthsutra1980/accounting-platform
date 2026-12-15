"""Plan 0021 BE3 — retention stamping against the test Postgres: the hooks
(bridge, post, draft delete, discard, failed / duplicate outcomes, re-queue,
Fix & re-check), the stamp pass (backfill floor), the delete pass's
re-derivation and a settings change's grace. Pure rules: test_retention_domain."""
from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import select, text

from app import deps
from app.adapters.persistence import models as m
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import retention as rules
from app.services import document_retention as svc
from test_async_extract import _hold, _Reader, _use
from test_bridge_route import (_bridge, _document, _items, _reading, env)  # noqa: F401
from test_duplicate_recheck import _put
from test_invoice_dedupe import _send, _setup

FROZEN = date(2026, 12, 15)


@pytest.fixture()
def frozen(monkeypatch):
    monkeypatch.setattr(svc, "today", lambda: FROZEN)
    return FROZEN


@contextmanager
def _tenant(engine, org, company):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, uuid.UUID(str(org)), uuid.UUID(str(company)))
        yield s


def _row(engine, org, company, doc_id):
    """The raw ORM row (the DTO has no ``updated_at``)."""
    with _tenant(engine, org, company) as s:
        row = s.scalars(select(m.Document).where(
            m.Document.id == uuid.UUID(str(doc_id)))).one()
        s.expunge(row)
        return row


def _stamp(engine, org, company, doc_id):
    r = _row(engine, org, company, doc_id)
    return r.retention_class, r.retain_until


def _set(engine, org, company, doc_id, **cols):
    """Force raw columns (updated_at too, which ORM writes would bump)."""
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    with _tenant(engine, org, company) as s:
        s.execute(text(f"UPDATE documents SET {sets} WHERE id = :id"),
                  {**cols, "id": doc_id})


def _ist_day(moment):
    return rules.ist_date(moment)


# --- hooks ------------------------------------------------------------------
def test_bridge_stamps_books_and_post_keeps_it(client, engine, env, frozen):  # noqa: F811
    doc = _document(client, _reading(day="2026-06-10"))
    assert _stamp(engine, env["org"], env["a"], doc) == (None, None)  # a hold
    _items(client, doc)
    assert _stamp(engine, env["org"], env["a"], doc) == (
        "books", date(2035, 3, 31))                                    # D1
    [v] = client.get("/api/v1/vouchers").json()["vouchers"]
    r = client.post(f"/api/v1/vouchers/{v['id']}/post")
    assert r.status_code == 200, r.text
    assert _stamp(engine, env["org"], env["a"], doc) == (
        "books", date(2035, 3, 31))


def test_deleting_the_only_draft_returns_the_document_to_hold(  # D8
        client, engine, env, frozen):  # noqa: F811
    doc = _document(client, _reading())
    _items(client, doc)
    [v] = client.get("/api/v1/vouchers").json()["vouchers"]
    assert client.delete(f"/api/v1/vouchers/{v['id']}").status_code == 200
    row = _row(engine, env["org"], env["a"], doc)
    assert (row.status, row.retention_class, row.retain_until) == (
        "bridged", None, None)


def test_stamping_never_moves_updated_at(client, engine, env, frozen):  # noqa: F811
    doc = _document(client, _reading())
    before = _row(engine, env["org"], env["a"], doc).updated_at
    with _tenant(engine, env["org"], env["a"]) as s:
        retention = repo.SqlRetentionRepo(s)
        retention.stamp(uuid.UUID(doc), retain_until=date(2030, 1, 1),
                        retention_class="books")
    assert _row(engine, env["org"], env["a"], doc).updated_at == before


def test_discard_stamps_short_30_days_on(client, engine):  # D4
    org, a, _b, _reader = _setup(client)
    doc = _send(client, "a.pdf")["id"]
    assert _stamp(engine, org, a, doc) == (None, None)
    assert client.delete(f"/api/v1/documents/{doc}").status_code == 204
    row = _row(engine, org, a, doc)
    assert row.retention_class == "short"
    assert row.retain_until == _ist_day(row.discarded_at) + timedelta(days=30)


def test_failed_stamps_short_and_requeue_returns_to_hold(  # D5 / D6
        client, engine):
    org, a, _b, _reader = _setup(client)
    _use(client, _Reader(failures=99))
    doc = _send(client, "a.pdf")["id"]
    row = _row(engine, org, a, doc)
    assert row.status == "failed" and row.retention_class == "short"
    assert row.retain_until == _ist_day(row.updated_at) + timedelta(days=30)

    _hold(client)                                  # the re-queued job waits
    assert client.post(f"/api/v1/documents/{doc}/requeue").status_code == 202
    assert _stamp(engine, org, a, doc) == (None, None)


def test_a_rejected_duplicate_is_short_and_fix_and_recheck_holds(  # D6
        client, engine):
    org, a, _b, _reader = _setup(client)
    _send(client, "first.pdf")
    dup = _send(client, "second.pdf")["id"]
    row = _row(engine, org, a, dup)
    assert row.status == "rejected_duplicate" and row.retention_class == "short"
    assert row.retain_until == _ist_day(row.updated_at) + timedelta(days=30)

    r = _put(client, dup, invoice_number="INV-9")
    assert r.status_code == 200, r.text
    row = _row(engine, org, a, dup)
    assert (row.status, row.retention_class, row.retain_until) == (
        "reviewed", None, None)


def test_a_stale_document_out_of_attempts_is_stamped_short(client, engine):
    from datetime import timedelta as td
    from test_async_extract import _claim
    from app.services.extraction_job import MAX_ATTEMPTS
    from app.domain import document_status as ds
    org, a, _b = _setup(client)[:3]
    _hold(client)
    doc = _send(client, "a.pdf")["id"]
    row_id = _row(engine, org, a, doc).id
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert _claim((str(org), str(a)), row_id) == attempt
        if attempt < MAX_ATTEMPTS:
            with deps.extraction_unit_of_work(uuid.UUID(str(org)),
                                              uuid.UUID(str(a))) as repos:
                repos.docs.settle_extraction(row_id, attempt=attempt,
                                             status=ds.QUEUED)
    deps.requeue_stale_extractions(stale_after=td(0))
    row = _row(engine, org, a, doc)
    assert row.status == "failed" and row.retention_class == "short"


# --- stamp pass (the backfill) ----------------------------------------------
def _stored(engine, org, a, **fields):
    with _tenant(engine, org, a) as s:
        return str(repo.SqlDocumentRepo(s).create(
            org_id=uuid.UUID(org), company_id=uuid.UUID(a), filename="x.pdf",
            storage_ref="local:org/x/company/y/2026/01/z.pdf", **fields).id)


def test_stamp_pass_floors_at_30_days_and_leaves_holds(client, engine, env):  # noqa: F811
    org, a = env["org"], env["a"]
    old_discard = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, old_discard, discarded_at="2026-10-01T05:00:00+00")
    held = _stored(engine, org, a, status="extracted")
    legacy = _stored(engine, org, a, status="failed")       # D9: no original
    _set(engine, org, a, legacy, storage_ref=None)
    failed = _stored(engine, org, a, status="failed")
    _set(engine, org, a, failed, updated_at="2026-12-10T05:00:00+00")

    with _tenant(engine, org, a) as s:
        res = svc.stamp_pass(repo.SqlRetentionRepo(s), uuid.UUID(a), on=FROZEN)
    assert (res.scanned, res.stamped) == (3, 2)             # legacy not listed
    assert _stamp(engine, org, a, old_discard) == ("short", date(2027, 1, 14))
    assert _stamp(engine, org, a, failed) == ("short", date(2027, 1, 14))
    assert _stamp(engine, org, a, held) == (None, None)
    assert _stamp(engine, org, a, legacy) == (None, None)

    with _tenant(engine, org, a) as s:                      # a second run
        assert svc.stamp_pass(repo.SqlRetentionRepo(s), uuid.UUID(a),
                              on=FROZEN).stamped == 0


# --- delete pass: re-derivation ----------------------------------------------
def test_confirm_due_restamps_and_skips_when_a_voucher_moved(  # D10
        client, engine, env, frozen):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _document(client, _reading(day="2026-06-10"))
    _items(client, doc)
    assert _stamp(engine, org, a, doc) == ("books", date(2035, 3, 31))
    # the voucher's date moved to the next FY without the hook running
    with _tenant(engine, org, a) as s:
        v = repo.SqlVoucherRepo(s).list_for_source_document(
            company_id=uuid.UUID(a), source_document_id=uuid.UUID(doc))[0]
        s.execute(text("UPDATE vouchers SET date = '2027-04-02' "
                       "WHERE id = :i"), {"i": v.id})
    with _tenant(engine, org, a) as s:
        assert svc.confirm_due(repo.SqlRetentionRepo(s), uuid.UUID(a),
                               uuid.UUID(doc), on=date(2035, 3, 31)) is False
    assert _stamp(engine, org, a, doc) == ("books", date(2036, 3, 31))
    with _tenant(engine, org, a) as s:                      # on the new date
        assert svc.confirm_due(repo.SqlRetentionRepo(s), uuid.UUID(a),
                               uuid.UUID(doc), on=date(2036, 3, 31)) is True


def test_confirm_due_clears_a_stamp_that_is_now_a_hold(client, engine, env):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _stored(engine, org, a, status="extracted")       # D7
    _set(engine, org, a, doc, retain_until="2020-01-01", retention_class="short")
    with _tenant(engine, org, a) as s:
        assert svc.confirm_due(repo.SqlRetentionRepo(s), uuid.UUID(a),
                               uuid.UUID(doc), on=FROZEN) is False
    assert _stamp(engine, org, a, doc) == (None, None)


def test_confirm_due_does_not_trust_a_missing_stamp(client, engine, env):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, doc, discarded_at="2020-01-01T00:00:00+00")
    with _tenant(engine, org, a) as s:                      # never stamped
        assert svc.confirm_due(repo.SqlRetentionRepo(s), uuid.UUID(a),
                               uuid.UUID(doc), on=FROZEN) is False
    # restamped with the sweep floor, so it is not due until 30 days on
    assert _stamp(engine, org, a, doc) == ("short", date(2027, 1, 14))


def test_confirm_due_a_correct_due_stamp_is_deletable(client, engine, env):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, doc, discarded_at="2026-11-01T05:00:00+00",
         retain_until="2026-12-01", retention_class="short")
    with _tenant(engine, org, a) as s:
        assert svc.confirm_due(repo.SqlRetentionRepo(s), uuid.UUID(a),
                               uuid.UUID(doc), on=FROZEN) is True
    assert _stamp(engine, org, a, doc) == ("short", date(2026, 12, 1))


# --- a settings change (D3) --------------------------------------------------
def test_lowering_years_counts_and_recomputes_with_grace(  # D3
        client, engine, env, frozen):  # noqa: F811
    org, a = env["org"], env["a"]
    with _tenant(engine, org, a) as s:                # no route adds an
        repo.SqlFinancialYearRepo(s).create(          # earlier FY (D-011)
            org_id=uuid.UUID(org), company_id=uuid.UUID(a),
            start_date=date(2016, 4, 1), end_date=date(2017, 3, 31),
            label="2016-17")
        repo.SqlRetentionRepo(s).set_company_years(uuid.UUID(a), 10)
    doc = _document(client, _reading(day="2016-07-01"))
    _items(client, doc)
    assert _stamp(engine, org, a, doc) == ("books", date(2027, 3, 31))

    with _tenant(engine, org, a) as s:
        retention = repo.SqlRetentionRepo(s)
        assert svc.eligible_count(retention, uuid.UUID(a), years=8,
                                  on=FROZEN) == 1
        assert svc.eligible_count(retention, uuid.UUID(a), years=10,
                                  on=FROZEN) == 0
        retention.set_company_years(uuid.UUID(a), 8)
        assert svc.recompute_company(retention, uuid.UUID(a), on=FROZEN) == 1
    assert _stamp(engine, org, a, doc) == ("books", date(2026, 12, 22))
    with _tenant(engine, org, a) as s:
        retention = repo.SqlRetentionRepo(s)
        assert svc.confirm_due(retention, uuid.UUID(a), uuid.UUID(doc),
                               on=date(2026, 12, 21)) is False
        assert svc.confirm_due(retention, uuid.UUID(a), uuid.UUID(doc),
                               on=date(2026, 12, 22)) is True
        # raising it again just moves the date later
        retention.set_company_years(uuid.UUID(a), 12)
        svc.recompute_company(retention, uuid.UUID(a), on=FROZEN)
    assert _stamp(engine, org, a, doc) == ("books", date(2029, 3, 31))


def test_effective_years_prefers_the_company_value():
    assert svc.effective_years(None, 8) == 8
    assert svc.effective_years(12, 8) == 12
