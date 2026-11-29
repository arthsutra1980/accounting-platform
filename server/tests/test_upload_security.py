"""Plan 0005 D0.3–D0.6 — secure upload and byte retention over the API."""
from __future__ import annotations

import hashlib
import io
import uuid
import zipfile

import pytest
from openpyxl import Workbook
from sqlalchemy import text

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import upload_types
from app.domain.gstr2a import parse_gstr2a
from app.ports.blob_storage import BlobAccessDenied, BlobStorageError
from app.services import document_storage
from test_documents import _org_two_companies

PDF = b"%PDF-1.4 fixed fixture bytes"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
JPG = b"\xff\xd8\xff\xe0" + b"0" * 16


def _xlsx(rows=(("hello",),), title="B2B") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _gstr2a_xlsx() -> bytes:
    return _xlsx([
        ("GSTIN of supplier", "Trade/Legal name", "Invoice number",
         "Invoice date", "Invoice Value", "Rate", "Taxable Value",
         "Central Tax Paid", "State/UT Tax Paid"),
        ("27AAAAA0000A1Z5", "Seller", "G-1", "10-04-2026", 118, 18, 100, 9, 9),
    ])


def _rezip(data: bytes, replace: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            if name not in replace:
                dst.writestr(name, src.read(name))
        for name, body in replace.items():
            dst.writestr(name, body)
    return out.getvalue()


def _post(client, path, *files):
    return client.post(path, files=[("files", f) for f in files])


def _upload(client, data=PDF, name="inv.pdf", path="/api/v1/extract",
            ctype="application/octet-stream"):
    return _post(client, path, (name, data, ctype))


def _rows(engine, org_id, company_id):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org_id, company_id)
        return repo.SqlDocumentRepo(s).list_for_company(uuid.UUID(company_id))


def _stored_files(client):
    return [p for p in client.blob_root.rglob("*") if p.is_file()]


@pytest.fixture()
def tenant(client):
    org_id, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    return org_id, a, b


@pytest.fixture()
def limits(client):
    """Shrink the upload limits for one test."""
    def _set(**changes):
        small = deps.get_settings().model_copy(update=changes)
        client.app.dependency_overrides[deps.get_settings] = lambda: small
    yield _set
    client.app.dependency_overrides.pop(deps.get_settings, None)


# --- retention ---------------------------------------------------------------
def test_upload_keeps_the_original_and_records_its_facts(client, engine, tenant):
    org_id, a, _b = tenant
    # the client lies about name and content type: neither is believed
    r = _upload(client, PDF, name="../../evil.exe", ctype="text/html")
    assert r.status_code == 200, r.text
    doc_id = r.json()["documents"][0]["id"]

    (row,) = _rows(engine, org_id, a)
    assert str(row.id) == doc_id
    assert row.content_sha256 == hashlib.sha256(PDF).hexdigest()
    assert row.byte_size == len(PDF)
    assert row.content_type == "application/pdf"
    assert row.storage_ref.startswith(f"local:org/{org_id}/company/{a}/")
    assert row.storage_ref.endswith(f"/{doc_id}.pdf")
    assert "evil" not in row.storage_ref

    blobs = deps.get_blob_storage()
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org_id, a)
        assert document_storage.read_original(
            repo.SqlDocumentRepo(s), blobs, row.id,
            org_id=uuid.UUID(org_id), company_id=uuid.UUID(a)) == PDF


@pytest.mark.parametrize("data,ext,content_type", [
    (PNG, "png", "image/png"), (JPG, "jpg", "image/jpeg")])
def test_images_are_stored_under_their_sniffed_type(client, engine, tenant,
                                                    data, ext, content_type):
    org_id, a, _b = tenant
    assert _upload(client, data, name="scan.pdf").status_code == 200
    (row,) = _rows(engine, org_id, a)
    assert row.storage_ref.endswith(f".{ext}")
    assert row.content_type == content_type


def test_gstr2a_upload_is_retained_with_its_id(client, engine, tenant):
    org_id, a, _b = tenant
    data = _gstr2a_xlsx()
    r = _upload(client, data, name="2a.xlsx", path="/api/v1/import/gstr2a")
    assert r.status_code == 200, r.text
    (doc,) = r.json()["documents"]
    assert doc["status"] == "extracted"
    assert doc["invoices"][0]["invoice_number"] == "G-1"
    (row,) = _rows(engine, org_id, a)
    assert str(row.id) == doc["id"] and row.kind == "gstr2a"
    assert row.byte_size == len(data) and row.storage_ref.endswith(".xlsx")


def test_unreadable_gstr2a_workbook_is_a_failed_document(client, tenant):
    r = _upload(client, _xlsx(), name="2a.xlsx", path="/api/v1/import/gstr2a")
    (doc,) = r.json()["documents"]
    assert doc["status"] == "failed"
    assert doc["invoices"][0]["exceptions"][0]["code"] == "GSTR2A_NO_ROWS"


def test_response_groups_invoices_by_document_in_upload_order(client, tenant):
    r = _post(client, "/api/v1/extract",
              ("one.pdf", PDF, "application/pdf"),
              ("two.pdf", PDF + b"2", "application/pdf"))
    docs = r.json()["documents"]
    assert [d["filename"] for d in docs] == ["one.pdf", "two.pdf"]
    assert docs[0]["id"] != docs[1]["id"]
    assert [d["invoices"][0]["source_file"] for d in docs] == [
        "one.pdf", "two.pdf"]
    # the batch-wide duplicate flag still sees across files
    assert any(e["code"] == "DUPLICATE_INVOICE"
               for e in docs[1]["invoices"][0]["exceptions"])


def test_openapi_documents_the_upload_response(client):
    spec = client.get("/openapi.json").json()
    for path in ("/api/v1/extract", "/api/v1/import/gstr2a"):
        schema = spec["paths"][path]["post"]["responses"]["200"]["content"][
            "application/json"]["schema"]
        assert schema["$ref"].endswith("/UploadResultOut")


# --- refusals ----------------------------------------------------------------
@pytest.mark.parametrize("path,data", [
    ("/api/v1/extract", b"<html><script>alert(1)</script></html>"),
    ("/api/v1/extract", b""),
    ("/api/v1/extract", b"MZ\x90\x00 executable"),
    ("/api/v1/extract", _xlsx()),                       # allowed type, wrong route
    ("/api/v1/import/gstr2a", PDF),
    ("/api/v1/import/gstr2a", _rezip(_xlsx(), {})[:40]),  # truncated zip
])
def test_wrong_content_is_415_and_nothing_is_saved(client, engine, tenant,
                                                   path, data):
    org_id, a, _b = tenant
    r = _upload(client, data, name="inv.pdf", path=path,
                ctype="application/pdf")
    assert r.status_code == 415, r.text
    assert _rows(engine, org_id, a) == [] and _stored_files(client) == []


def test_a_plain_zip_is_not_an_xlsx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<x/>")
    assert upload_types.sniff(buf.getvalue()) is None


def test_one_bad_file_refuses_the_whole_batch(client, engine, tenant):
    org_id, a, _b = tenant
    r = _post(client, "/api/v1/extract",
              ("ok.pdf", PDF, "application/pdf"),
              ("bad.pdf", b"nope", "application/pdf"))
    assert r.status_code == 415
    assert _rows(engine, org_id, a) == [] and _stored_files(client) == []


def test_oversize_file_is_413(client, engine, tenant, limits):
    org_id, a, _b = tenant
    limits(max_upload_file_bytes=len(PDF))
    assert _upload(client, PDF).status_code == 200      # exactly at the cap
    assert _upload(client, PDF + b"x").status_code == 413
    assert len(_rows(engine, org_id, a)) == 1


def test_too_many_files_is_413(client, tenant, limits):
    limits(max_upload_files=2)
    one = ("a.pdf", PDF, "application/pdf")
    assert _post(client, "/api/v1/extract", one, one, one).status_code == 413


def test_total_over_the_request_cap_is_413(client, tenant, limits):
    limits(max_upload_request_bytes=len(PDF) * 2 - 1)
    one = ("a.pdf", PDF, "application/pdf")
    assert _post(client, "/api/v1/extract", one, one).status_code == 413


@pytest.mark.parametrize("path", ["/api/v1/extract", "/api/v1/import/gstr2a"])
@pytest.mark.parametrize("chunked", [False, True])
def test_oversize_request_is_refused_before_parsing(client, monkeypatch, path,
                                                    chunked):
    """The middleware cap: no sign-in or handler needed to turn it away, with a
    declared length or a chunked body."""
    from app.api import upload_limit
    monkeypatch.setattr(upload_limit, "_MULTIPART_ALLOWANCE", 0)
    monkeypatch.setenv("MAX_UPLOAD_REQUEST_BYTES", "1000")
    deps.get_settings.cache_clear()
    body = (b"--B\r\nContent-Disposition: form-data; name=\"files\"; "
            b"filename=\"a.pdf\"\r\n\r\n" + b"%PDF-" + b"0" * 5000
            + b"\r\n--B--\r\n")
    content = iter([body[:500], body[500:]]) if chunked else body
    r = client.post(path, content=content, headers={
        "content-type": "multipart/form-data; boundary=B"})
    deps.get_settings.cache_clear()
    assert r.status_code == 413, r.text


# --- xlsx guard --------------------------------------------------------------
def test_zip_bomb_is_refused(client, engine, tenant):
    org_id, a, _b = tenant
    bomb = _rezip(_xlsx(), {"xl/media/pad.bin": b"\0" * (20 * 1024 * 1024)})
    assert len(bomb) < 100_000
    r = _upload(client, bomb, name="b.xlsx", path="/api/v1/import/gstr2a")
    assert r.status_code == 422 and "compression ratio" in r.text
    assert _rows(engine, org_id, a) == [] and _stored_files(client) == []


def test_uncompressed_size_cap(client, tenant, limits):
    limits(max_xlsx_uncompressed_bytes=100)
    r = _upload(client, _xlsx(), name="b.xlsx", path="/api/v1/import/gstr2a")
    assert r.status_code == 422 and "too large" in r.text


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_entity_declarations_are_refused(encoding):
    hostile = (f'<?xml version="1.0" encoding="{encoding}"?>'
               '<!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
               '<r>&b;</r>').encode(encoding)
    data = _rezip(_xlsx(), {"xl/sharedStrings.xml": hostile})
    with pytest.raises(upload_types.UnsafeWorkbook, match="DTD"):
        upload_types.check_workbook(data, max_uncompressed_bytes=10**8)


def test_ordinary_workbook_passes_the_guard():
    upload_types.check_workbook(_gstr2a_xlsx(),
                                max_uncompressed_bytes=10**8)


def test_far_away_cell_does_not_expand_the_sheet():
    """read_only openpyxl would pad this to 1M rows x 16k columns."""
    wb = Workbook()
    wb.active.title = "B2B"
    wb.active["XFD1048576"] = "x"
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ValueError, match="rows"):
        parse_gstr2a(buf.getvalue(), "far.xlsx")


# --- fail closed -------------------------------------------------------------
class _FailingSecondPut:
    def __init__(self, inner):
        self.inner, self.puts = inner, 0

    def put(self, key, data, content_type):
        self.puts += 1
        if self.puts == 2:
            raise BlobStorageError("disk full")
        return self.inner.put(key, data, content_type)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_storage_failure_saves_nothing_and_removes_earlier_bytes(client, engine,
                                                                 tenant):
    org_id, a, _b = tenant
    failing = _FailingSecondPut(deps.get_blob_storage())
    client.app.dependency_overrides[deps.get_blob_storage] = lambda: failing
    r = _post(client, "/api/v1/extract",
              ("one.pdf", PDF, "application/pdf"),
              ("two.pdf", PDF + b" two", "application/pdf"))
    assert r.status_code == 503 and "nothing was saved" in r.text
    assert failing.puts == 2
    assert _rows(engine, org_id, a) == [] and _stored_files(client) == []


def test_rollback_hooks_run_when_the_commit_itself_fails(engine):
    undone = []
    gen = deps.transactional_session(make_session_factory(engine))
    session = next(gen)
    deps.get_on_rollback(session)(lambda: undone.append(True))
    # a deferred constraint that only fails at COMMIT
    session.execute(text(
        "CREATE TEMP TABLE t_commit_fail (a int UNIQUE DEFERRABLE "
        "INITIALLY DEFERRED) ON COMMIT DROP"))
    session.execute(text("INSERT INTO t_commit_fail VALUES (1), (1)"))
    with pytest.raises(Exception, match="duplicate key"):
        next(gen)
    assert undone == [True]


def test_rollback_hooks_do_not_run_after_a_commit(engine):
    undone = []
    gen = deps.transactional_session(make_session_factory(engine))
    deps.get_on_rollback(next(gen))(lambda: undone.append(True))
    assert next(gen, "done") == "done" and undone == []


# --- D0.6 tenant isolation ---------------------------------------------------
def test_company_b_cannot_read_company_a_bytes(client, engine, tenant):
    org_id, a, b = tenant
    _upload(client)
    (row,) = _rows(engine, org_id, a)
    blobs = deps.get_blob_storage()
    org, co_b = uuid.UUID(org_id), uuid.UUID(b)

    # wall 1: RLS hides the row, so B cannot even obtain the ref
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org_id, b)
        with pytest.raises(LookupError):
            document_storage.read_original(
                repo.SqlDocumentRepo(s), blobs, row.id,
                org_id=org, company_id=co_b)
    # wall 2: even holding the ref, the adapter refuses it for B
    with pytest.raises(BlobAccessDenied):
        blobs.get(row.storage_ref, org_id=org, company_id=co_b)


def test_no_route_serves_bytes_or_accepts_a_ref(client, engine, tenant):
    org_id, a, _b = tenant
    doc_id = _upload(client).json()["documents"][0]["id"]
    assert "storage_ref" not in client.get(f"/api/v1/documents/{doc_id}").text
    spec = client.get("/openapi.json").text
    assert "storage_ref" not in spec
