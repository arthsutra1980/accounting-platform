"""Plan 0021 BE5 — the nightly cleanup of stored originals
(``python -m app.cleanup_originals``): which originals go on which night, the
re-derivation under the row lock, idempotency, crash recovery, failure
handling, the advisory lock, dry run, backfill and RLS. Needs the test
Postgres; storage is a recording stub (never a real bucket)."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import select, text

from app import cleanup_originals, deps
from app.adapters.persistence import models as m
from app.adapters.persistence import repositories as repo
from app.ports.blob_storage import BlobStorageError
from app.services import document_retention as svc
from app.services import original_cleanup
from test_bridge_route import _document, _items, _reading, env  # noqa: F401
from test_document_retention import (FROZEN, _row, _set, _stamp, _stored,
                                      _tenant)


class _Blobs:
    """Records deletes; refs in ``broken`` raise like a flaky bucket."""

    def __init__(self, inner):
        self._inner = inner               # uploads / reads still work
        self.deleted: list[str] = []
        self.broken: set[str] = set()

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def delete(self, ref, *, org_id, company_id):
        if ref in self.broken:
            raise BlobStorageError("R2 is down")
        if not ref.startswith("local:"):  # the real adapter judges the scheme
            self._inner.delete(ref, org_id=org_id, company_id=company_id)
        self.deleted.append(ref)       # a missing object is success too


@pytest.fixture()
def blobs(client, monkeypatch):
    stub = _Blobs(deps.get_blob_storage())
    getter = lambda: stub                       # noqa: E731
    getter.cache_clear = lambda: None
    monkeypatch.setattr(deps, "get_blob_storage", getter)
    monkeypatch.setattr(svc, "today", lambda: FROZEN)
    return stub


def _run(**kw):
    kw.setdefault("as_of", FROZEN)
    return deps.cleanup_originals(**kw)


def _due(engine, org, company, *, retain_until="2026-12-01", klass="short",
         ref=None, **fields):
    """A stored document, discarded long ago and stamped ``retain_until``."""
    doc = _stored(engine, org, company, status="extracted", **fields)
    cols = dict(discarded_at="2026-10-01T05:00:00+00",
                retain_until=retain_until, retention_class=klass)
    if ref:
        cols["storage_ref"] = ref
    _set(engine, org, company, doc, **cols)
    return doc


def _audits(engine, org, company, doc=None):
    with _tenant(engine, org, company) as s:
        q = select(m.AuditLog).where(m.AuditLog.action ==
                                     "document.original_delete")
        if doc:
            q = q.where(m.AuditLog.entity_id == uuid.UUID(str(doc)))
        rows = s.scalars(q).all()
        for r in rows:
            s.expunge(r)
        return rows


# --- who goes, and when -----------------------------------------------------
def test_d3_is_kept_on_the_21st_and_deleted_on_the_22nd(  # D3
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    with _tenant(engine, org, a) as s:
        repo.SqlFinancialYearRepo(s).create(
            org_id=uuid.UUID(org), company_id=uuid.UUID(a),
            start_date=date(2016, 4, 1), end_date=date(2017, 3, 31),
            label="2016-17")
        repo.SqlRetentionRepo(s).set_company_years(uuid.UUID(a), 10)
    doc = _document(client, _reading(day="2016-07-01"))
    _items(client, doc)
    with _tenant(engine, org, a) as s:
        retention = repo.SqlRetentionRepo(s)
        retention.set_company_years(uuid.UUID(a), 8)
        svc.recompute_company(retention, uuid.UUID(a), on=FROZEN)
    ref = _row(engine, org, a, doc).storage_ref
    assert _stamp(engine, org, a, doc) == ("books", date(2026, 12, 22))

    kept = _run(as_of=date(2026, 12, 21))
    assert kept.deleted == 0 and blobs.deleted == []
    assert _row(engine, org, a, doc).storage_ref == ref

    done = _run(as_of=date(2026, 12, 22))
    assert (done.deleted, done.failed) == (1, 0)
    assert blobs.deleted == [ref]
    row = _row(engine, org, a, doc)
    assert row.storage_ref is None and row.original_deleted_at is not None
    assert (row.retention_class, row.retain_until) == (
        "books", date(2026, 12, 22))             # kept for the record
    assert row.content_sha256                    # duplicate detection stays
    [audit] = _audits(engine, org, a, doc)
    assert audit.actor_user_id is None and str(audit.company_id) == a
    assert audit.entity_type == "document"
    assert audit.after_json["retention_class"] == "books"
    assert audit.after_json["retain_until"] == "2026-12-22"
    assert audit.after_json["years"] == 8
    assert audit.after_json["as_of"] == "2026-12-22"
    assert audit.after_json["storage_key"] == ref.split(":", 1)[1]


def test_short_class_documents_go_and_holds_never_do(  # D4 D5 D7 D8
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    discarded = _due(engine, org, a, byte_size=1000,
                     ref="local:org/o/company/c/2026/10/d4.pdf")
    failed = _stored(engine, org, a, status="failed")
    _set(engine, org, a, failed, updated_at="2026-11-01T05:00:00+00",
         retain_until="2026-12-01", retention_class="short")
    extracted = _stored(engine, org, a, status="extracted")          # D7
    bridged_no_voucher = _stored(engine, org, a, status="bridged")   # D8
    for held in (extracted, bridged_no_voucher):
        # a wrong stamp on a hold: the delete pass must not trust it
        _set(engine, org, a, held, retain_until="2020-01-01",
             retention_class="books")

    summary = _run()
    assert (summary.deleted, summary.skipped, summary.failed) == (2, 2, 0)
    assert summary.bytes_freed == 1000
    assert len(blobs.deleted) == 2
    for held in (extracted, bridged_no_voucher):
        row = _row(engine, org, a, held)
        assert row.storage_ref is not None and row.original_deleted_at is None
        assert (row.retain_until, row.retention_class) == (None, None)
    assert _row(engine, org, a, discarded).storage_ref is None
    assert _row(engine, org, a, failed).storage_ref is None


def test_d10_a_moved_voucher_restamps_and_skips(  # D10
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _document(client, _reading(day="2026-06-10"))
    _items(client, doc)
    assert _stamp(engine, org, a, doc) == ("books", date(2035, 3, 31))
    with _tenant(engine, org, a) as s:
        s.execute(text("UPDATE vouchers SET date = '2027-04-02' "
                       "WHERE source_document_id = :d"), {"d": doc})
    first = _run(as_of=date(2035, 3, 31))
    assert (first.deleted, first.skipped) == (1 - 1, 1)
    assert _stamp(engine, org, a, doc) == ("books", date(2036, 3, 31))
    assert _row(engine, org, a, doc).storage_ref is not None
    assert blobs.deleted == []
    assert _run(as_of=date(2036, 3, 31)).deleted == 1


def test_legacy_rows_without_an_original_are_ignored(  # D9
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    legacy = _due(engine, org, a)
    _set(engine, org, a, legacy, storage_ref=None)
    summary = _run()
    assert (summary.deleted, summary.skipped) == (0, 0)
    assert _audits(engine, org, a) == []


# --- stamp pass / backfill ---------------------------------------------------
def test_stamp_only_backfills_with_the_30_day_floor_and_deletes_nothing(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, doc, discarded_at="2026-10-01T05:00:00+00")
    summary = _run(stamp_only=True)
    assert (summary.stamped, summary.deleted) == (1, 0)
    assert _stamp(engine, org, a, doc) == ("short", date(2027, 1, 14))
    assert blobs.deleted == []
    # a normal run on the same day does not delete what it just stamped
    other = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, other, discarded_at="2026-10-01T05:00:00+00")
    summary = _run()
    assert (summary.stamped, summary.deleted) == (1, 0)
    # ... but 30 days on it is due
    assert _run(as_of=date(2027, 1, 14)).deleted == 2


# --- idempotency, failures, crashes ------------------------------------------
def test_a_rerun_deletes_nothing_twice_and_writes_no_new_audit_rows(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    _due(engine, org, a)
    _due(engine, org, a)
    assert _run().deleted == 2
    audits = len(_audits(engine, org, a))
    again = _run()
    assert (again.deleted, again.skipped, again.failed) == (0, 0, 0)
    assert len(blobs.deleted) == 2 and len(_audits(engine, org, a)) == audits


def test_one_storage_failure_does_not_stop_the_rest_and_exits_1(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    good1 = _due(engine, org, a, ref="local:org/o/company/c/2026/10/g1.pdf")
    bad = _due(engine, org, a, ref="local:org/o/company/c/2026/10/bad.pdf")
    good2 = _due(engine, org, a, ref="local:org/o/company/c/2026/10/g2.pdf")
    blobs.broken.add("local:org/o/company/c/2026/10/bad.pdf")

    assert cleanup_originals.main(["--as-of", "2026-12-15"]) == 1
    assert _row(engine, org, a, good1).storage_ref is None
    assert _row(engine, org, a, good2).storage_ref is None
    unchanged = _row(engine, org, a, bad)
    assert unchanged.storage_ref.endswith("bad.pdf")
    assert unchanged.original_deleted_at is None
    assert _audits(engine, org, a, bad) == []

    blobs.broken.clear()                         # the bucket is back
    assert cleanup_originals.main(["--as-of", "2026-12-15"]) == 0
    assert _row(engine, org, a, bad).storage_ref is None
    assert len(_audits(engine, org, a)) == 3


def test_an_original_in_another_backend_is_skipped_not_failed(
        client, engine, env, blobs):  # noqa: F811
    """Plan 0021 F1: a ``r2:`` ref seen by a local-disk run (or ``local:`` by an
    R2 run) can't be reached here. That is no outage: skipped, exit 0, row and
    audit trail untouched, and the next run skips it again."""
    org, a = env["org"], env["a"]
    good = _due(engine, org, a, ref="local:org/o/company/c/2026/10/ok.pdf")
    foreign_ref = f"r2:org/{org}/company/{a}/2026/10/elsewhere.pdf"
    foreign = _due(engine, org, a, ref=foreign_ref)

    summary = _run()
    assert (summary.deleted, summary.skipped, summary.failed) == (1, 1, 0)
    assert cleanup_originals.main(["--as-of", "2026-12-15"]) == 0
    kept = _row(engine, org, a, foreign)
    assert kept.storage_ref == foreign_ref
    assert kept.original_deleted_at is None
    assert _audits(engine, org, a, foreign) == []
    assert _row(engine, org, a, good).storage_ref is None


def test_a_crash_after_the_object_delete_is_repaired_by_the_next_run(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    ref = "local:org/o/company/c/2026/10/crash.pdf"
    doc = _due(engine, org, a, ref=ref)

    @contextmanager
    def crashing(org_id, company_id):             # the commit "fails"
        before = len(blobs.deleted)
        with deps.cleanup_unit_of_work(org_id, company_id) as repos:
            yield repos
            if len(blobs.deleted) > before:   # only a batch that deleted
                raise RuntimeError("connection lost before commit")

    with deps.get_session_factory()() as s, s.begin():
        companies = repo.SqlCompanyRepo(s).list_all()
    with pytest.raises(RuntimeError):
        original_cleanup.run_cleanup(
            companies=[c for c in companies if str(c.id) == a],
            work=crashing, blobs=blobs, as_of=FROZEN)
    assert blobs.deleted == [ref]                 # the object is gone ...
    row = _row(engine, org, a, doc)
    assert row.storage_ref == ref and row.original_deleted_at is None  # ... the row says no
    assert _audits(engine, org, a, doc) == []

    summary = _run()                              # delete again (no-op) + record
    assert summary.deleted == 1
    assert blobs.deleted == [ref, ref]
    assert _row(engine, org, a, doc).storage_ref is None
    assert len(_audits(engine, org, a, doc)) == 1


def test_a_run_holding_the_lock_makes_a_second_run_do_nothing(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    doc = _due(engine, org, a)
    with engine.connect().execution_options(
            isolation_level="AUTOCOMMIT") as other:
        assert other.execute(text("SELECT pg_try_advisory_lock(:k)"),
                             {"k": deps.CLEANUP_LOCK_KEY}).scalar()
        assert _run() is None
        assert cleanup_originals.main(["--as-of", "2026-12-15"]) == 0
        other.execute(text("SELECT pg_advisory_unlock(:k)"),
                      {"k": deps.CLEANUP_LOCK_KEY})
    assert blobs.deleted == []
    assert _row(engine, org, a, doc).storage_ref is not None
    assert _run().deleted == 1                    # and the lock was released


def test_the_lock_is_released_even_when_a_run_raises(
        client, engine, env, blobs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(original_cleanup, "run_cleanup",
                        lambda **kw: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        _run()
    monkeypatch.undo()
    assert _run() is not None


# --- dry run ----------------------------------------------------------------
def test_dry_run_changes_nothing_and_reports_what_would_happen(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    due = _due(engine, org, a, byte_size=500)
    fresh = _stored(engine, org, a, status="extracted")
    _set(engine, org, a, fresh, discarded_at="2026-10-01T05:00:00+00")

    summary = _run(dry_run=True)
    assert (summary.stamped, summary.deleted, summary.bytes_freed) == (1, 1, 500)
    assert "dry run" in summary.line() and "would delete=1" in summary.line()
    assert blobs.deleted == []
    row = _row(engine, org, a, due)
    assert row.storage_ref is not None and row.original_deleted_at is None
    assert _stamp(engine, org, a, fresh) == (None, None)      # not stamped
    assert _audits(engine, org, a) == []
    assert cleanup_originals.main(["--dry-run", "--as-of", "2026-12-15"]) == 0


# --- batches and the cap ------------------------------------------------------
def test_batches_commit_separately_and_max_caps_the_run(
        client, engine, env, blobs):  # noqa: F811
    org, a = env["org"], env["a"]
    docs = [_due(engine, org, a, ref=f"local:org/o/company/c/2026/10/{i}.pdf",
                 retain_until=f"2026-11-0{i + 1}")
            for i in range(0, 3)]
    capped = _run(batch=1, max_documents=2)
    assert capped.deleted == 2
    assert [_row(engine, org, a, d).storage_ref is None for d in docs] == [
        True, True, False]                         # oldest date first
    assert _run(batch=2).deleted == 1


# --- RLS ----------------------------------------------------------------------
def test_a_run_sees_every_company_and_audits_under_the_right_one(
        client, engine, env, blobs):  # noqa: F811
    org, a, b = env["org"], env["a"], env["b"]
    in_a = _due(engine, org, a)
    in_b = _due(engine, org, b)
    summary = _run()
    assert (summary.companies >= 2, summary.deleted) == (True, 2)
    assert [str(r.company_id) for r in _audits(engine, org, a, in_a)] == [a]
    assert [str(r.company_id) for r in _audits(engine, org, b, in_b)] == [b]
    assert _audits(engine, org, a, in_b) == []     # not visible across tenants


# --- the command line ---------------------------------------------------------
def test_command_line_options():
    args = cleanup_originals.parse_args(
        ["--dry-run", "--stamp-only", "--as-of", "2026-12-22", "--batch", "50",
         "--max", "9"])
    assert (args.dry_run, args.stamp_only, args.as_of, args.batch,
            args.max_documents) == (True, True, date(2026, 12, 22), 50, 9)
    defaults = cleanup_originals.parse_args([])
    assert (defaults.as_of, defaults.batch, defaults.max_documents) == (
        None, 200, 50_000)
    with pytest.raises(SystemExit):
        cleanup_originals.parse_args(["--batch", "0"])
