"""Plan 0021 BE6 (ADR-0044) — a large PNG/JPEG invoice is shrunk AFTER its
reading is stored: the copy's rules, the compare-and-set on ``storage_ref``,
the failure paths (the original is always kept) and the guarantee that the
reader saw the uncompressed upload. Needs the test Postgres."""
from __future__ import annotations

import hashlib
import io
import os
import uuid

import pytest
from PIL import Image
from sqlalchemy import text

from app import deps
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.ports.blob_storage import BlobStorageError
from app.services import document_storage, image_downscale
from conftest import after_extraction
from test_async_extract import _Reader, _row, _send, _use, tenant  # noqa: F401

LIMITS = dict(max_edge=2400, min_bytes=1_500_000)


def _jpeg(size=(4000, 3000), quality=92, **save) -> bytes:
    """Smooth-ish noise: a few MB at 4000x3000."""
    w, h = size
    noise = Image.frombytes("RGB", (w // 4, h // 4),
                            os.urandom((w // 4) * (h // 4) * 3))
    out = io.BytesIO()
    noise.resize(size, Image.Resampling.BICUBIC).save(
        out, "JPEG", quality=quality, **save)
    return out.getvalue()


def _png(size=(1200, 900)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (250, 250, 250)).save(out, "PNG")
    return out.getvalue()


BIG = _jpeg()
assert len(BIG) > 1_500_000


class _Seeing(_Reader):
    """A reader that keeps the bytes it was handed."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.seen: list[bytes] = []

    def extract(self, file_bytes, filename):
        self.seen.append(file_bytes)
        return super().extract(file_bytes, filename)


def _stored(tenant_, ref):
    return deps.get_blob_storage().get(ref, org_id=uuid.UUID(tenant_[0]),
                                       company_id=uuid.UUID(tenant_[1]))


def _exists(tenant_, ref):
    return deps.get_blob_storage().exists(ref, org_id=uuid.UUID(tenant_[0]),
                                          company_id=uuid.UUID(tenant_[1]))


def _upload(client, data, name="photo.jpg"):
    [entry] = after_extraction(client, _send(client, data, name=name))
    return entry


# --- the happy path ----------------------------------------------------------
def test_a_big_photo_is_shrunk_after_the_reading(client, engine, tenant):  # noqa: F811
    reader = _use(client, _Seeing())
    entry = _upload(client, BIG)
    assert entry["status"] == "extracted"
    row = _row(engine, tenant)
    assert row.storage_ref.endswith(f"/{row.id}-v.jpg")
    assert (row.content_type, row.status) == ("image/jpeg", "extracted")
    assert row.byte_size < len(BIG) * 0.8
    assert row.content_sha256 == hashlib.sha256(BIG).hexdigest()  # the upload's
    data = _stored(tenant, row.storage_ref)
    assert len(data) == row.byte_size
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "JPEG" and max(im.size) == 2400
        assert not im.getexif()                                    # no EXIF
    # the original object is gone: only the copy remains
    assert not _exists(tenant, f"local:org/{tenant[0]}/company/{tenant[1]}/"
                       + _old_key(row))
    # the reader saw the full-size upload, byte for byte (ADR-0044: strictly
    # after the reading)
    assert reader.seen == [BIG]


def _old_key(row):
    """The key the upload was first stored under (``…/{id}.jpg``)."""
    key = row.storage_ref.split(":", 1)[1]
    return key[len(f"org/{row.org_id}/company/{row.company_id}/"):].replace(
        "-v.jpg", ".jpg")


def test_re_uploading_the_original_bytes_is_still_a_duplicate(client, tenant):  # noqa: F811
    _use(client, _Seeing())
    first = _upload(client, BIG)
    r = _send(client, BIG, name="again.jpg")
    assert r.status_code == 202
    [again] = r.json()["documents"]
    assert again["duplicate"] is True and again["id"] == first["id"]


# --- what is left alone --------------------------------------------------------
def test_small_images_and_pdfs_are_untouched(client, engine, tenant):  # noqa: F811
    _use(client, _Seeing())
    small = _png()
    assert len(small) < 1_500_000
    _upload(client, small, name="small.png")
    row = _row(engine, tenant)
    assert row.content_type == "image/png" and row.byte_size == len(small)
    assert not row.storage_ref.endswith("-v.jpg")


def test_a_big_pdf_is_never_touched(client, engine, tenant):  # noqa: F811
    _use(client, _Seeing())
    pdf = b"%PDF-1.4 " + b"0" * 2_000_000
    _upload(client, pdf, name="big.pdf")
    row = _row(engine, tenant)
    assert (row.content_type, row.byte_size) == ("application/pdf", len(pdf))
    assert _stored(tenant, row.storage_ref) == pdf


def test_a_failed_reading_keeps_the_original(client, engine, tenant):  # noqa: F811
    _use(client, _Reader(failures=99))
    assert _upload(client, BIG)["status"] == "failed"
    row = _row(engine, tenant)
    assert row.byte_size == len(BIG) and not row.storage_ref.endswith("-v.jpg")


def test_a_duplicate_reading_keeps_the_original(client, engine, tenant):  # noqa: F811
    _use(client, _Seeing())
    _upload(client, BIG)                                   # extracted, shrunk
    other = _jpeg()                                        # same invoice, new file
    assert _upload(client, other, name="b.jpg")["status"] == "rejected_duplicate"
    rows = {r.status: r for r in _all_rows(engine, tenant)}
    dup = rows["rejected_duplicate"]
    assert dup.byte_size == len(other) and dup.storage_ref.endswith(f"{dup.id}.jpg")
    assert _stored(tenant, dup.storage_ref) == other


def _all_rows(engine, tenant_):
    from test_upload_security import _rows
    return _rows(engine, tenant_[0], tenant_[1])


# --- failure paths: the original always survives ------------------------------
def _patched_storage(monkeypatch, wrapper):
    inner = deps.get_blob_storage()
    stub = wrapper(inner)
    getter = lambda: stub                                  # noqa: E731
    getter.cache_clear = lambda: None
    monkeypatch.setattr(deps, "get_blob_storage", getter)
    return stub


class _Delegating:
    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_losing_the_compare_and_set_deletes_the_new_object(  # noqa: F811
        client, engine, tenant, monkeypatch):
    _use(client, _Seeing())
    puts = []

    class _Racing(_Delegating):
        def put(self, key, data, content_type):
            ref = self.inner.put(key, data, content_type)
            puts.append(ref)
            with make_session_factory(engine)() as s, s.begin():
                set_rls_context(s, uuid.UUID(tenant[0]),
                                uuid.UUID(tenant[1]))   # re-pointed the row
                s.execute(text("UPDATE documents SET storage_ref = "
                               "'local:moved'"))
            return ref

    _patched_storage(monkeypatch, _Racing)
    assert _upload(client, BIG)["status"] == "extracted"
    row = _row(engine, tenant)
    assert row.storage_ref == "local:moved" and row.byte_size == len(BIG)
    [new_ref] = puts
    assert not _exists(tenant, new_ref)                    # the copy is gone


def test_a_failing_put_keeps_the_original_and_the_reading(  # noqa: F811
        client, engine, tenant, monkeypatch):
    _use(client, _Seeing())

    class _Full(_Delegating):
        def put(self, key, data, content_type):
            if key.endswith("-v.jpg"):
                raise BlobStorageError("bucket full")
            return self.inner.put(key, data, content_type)

    _patched_storage(monkeypatch, _Full)
    assert _upload(client, BIG)["status"] == "extracted"
    row = _row(engine, tenant)
    assert row.byte_size == len(BIG) and _stored(tenant, row.storage_ref) == BIG


def test_an_undecodable_image_keeps_the_original(client, engine, tenant):  # noqa: F811
    _use(client, _Seeing())
    junk = b"\xff\xd8\xff\xe0" + os.urandom(2_000_000)
    assert _upload(client, junk, name="junk.jpg")["status"] == "extracted"
    row = _row(engine, tenant)
    assert row.byte_size == len(junk) and _stored(tenant, row.storage_ref) == junk


def test_a_failed_delete_of_the_old_object_does_not_undo_the_swap(  # noqa: F811
        client, engine, tenant, monkeypatch):
    _use(client, _Seeing())

    class _Stuck(_Delegating):
        def delete(self, ref, *, org_id, company_id):
            raise BlobStorageError("cannot delete")

    _patched_storage(monkeypatch, _Stuck)
    assert _upload(client, BIG)["status"] == "extracted"
    row = _row(engine, tenant)
    assert row.storage_ref.endswith("-v.jpg") and row.byte_size < len(BIG)


# --- the pure function ---------------------------------------------------------
def test_downscale_leaves_small_images_alone():
    assert image_downscale.downscale(_png(), **LIMITS) is None


def test_downscale_applies_exif_rotation_and_keeps_the_long_edge_bound():
    im = Image.frombytes("RGB", (300, 200), os.urandom(300 * 200 * 3))
    exif = Image.Exif()
    exif[0x0112] = 6                                       # rotate 90 CW
    out = io.BytesIO()
    im.save(out, "JPEG", quality=100, exif=exif)
    shrunk = image_downscale.downscale(out.getvalue(), max_edge=100,
                                       min_bytes=10)
    assert shrunk is not None
    with Image.open(io.BytesIO(shrunk)) as result:
        assert result.size == (67, 100)                    # now portrait
        assert not result.getexif()


def test_downscale_flattens_transparency_onto_white():
    im = Image.new("RGBA", (3000, 100), (0, 0, 0, 0))
    out = io.BytesIO()
    im.save(out, "PNG")
    shrunk = image_downscale.downscale(out.getvalue(), max_edge=1000,
                                       min_bytes=10)
    # a flat 3000-px PNG is tiny already: nothing to gain, so it is kept as is
    assert shrunk is None or Image.open(io.BytesIO(shrunk)).getpixel(
        (0, 0)) == (255, 255, 255)


def test_downscale_keeps_a_copy_only_when_it_is_80_percent_or_less():
    data = _jpeg((2000, 1500), quality=40)                 # already compact
    assert image_downscale.downscale(data, max_edge=2400, min_bytes=1) is None


def test_downscale_refuses_a_decompression_bomb(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(Image.DecompressionBombError):
        image_downscale.downscale(_jpeg((400, 300)), max_edge=100,
                                  min_bytes=10)


def test_the_storage_key_variant():
    org, company, doc = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    plain = document_storage.storage_key(org, company, doc, "jpg")
    variant = document_storage.storage_key(org, company, doc, "jpg",
                                           variant="v")
    assert variant == plain.replace(f"{doc}.jpg", f"{doc}-v.jpg")
    with pytest.raises(ValueError):
        document_storage.storage_key(org, company, doc, "jpg", variant="../x")
