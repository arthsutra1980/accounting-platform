"""Plan 0005 D0.1/D0.2/D0.6 — the local-disk BlobStorage adapter and the server
key helper. Pure filesystem tests (no database)."""
from __future__ import annotations

import datetime as dt
import os
import stat
import uuid

import pytest

from app.adapters.storage.local_disk import LocalDiskBlobStorage
from app.adapters.storage.signed_links import LinkClaims, read_token
from app.ports.blob_storage import (MAX_PRESIGN_TTL, BlobAccessDenied,
                                    BlobNotFound, BlobNotSupported,
                                    BlobStorageError,
                                    tenant_prefix)
from app.services.document_storage import storage_key

ORG, CO_A, CO_B, DOC = (uuid.uuid4() for _ in range(4))
TENANT = dict(org_id=ORG, company_id=CO_A)


@pytest.fixture()
def store(tmp_path):
    return LocalDiskBlobStorage(tmp_path / "store")


def _key(company=CO_A, doc=DOC):
    return storage_key(ORG, company, doc, "pdf", on=dt.date(2026, 4, 10))


def test_storage_key_is_the_tenant_scoped_server_scheme():
    assert _key() == f"org/{ORG}/company/{CO_A}/2026/04/{DOC}.pdf"


@pytest.mark.parametrize("ext", ["exe", "html", "PDF", "pdf/../../x", "", ".pdf"])
def test_storage_key_refuses_extensions_outside_the_allowlist(ext):
    with pytest.raises(ValueError):
        storage_key(ORG, CO_A, DOC, ext)


def test_storage_key_refuses_non_uuid_parts():
    with pytest.raises(ValueError):
        storage_key("../..", CO_A, DOC, "pdf")


def test_round_trip_with_private_modes(store, tmp_path):
    ref = store.put(_key(), b"original bytes", "application/pdf")
    assert ref == f"local:{_key()}"
    assert store.exists(ref, **TENANT)
    assert store.get(ref, **TENANT) == b"original bytes"

    path = tmp_path / "store" / _key()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    for directory in (tmp_path / "store", path.parent):
        assert stat.S_IMODE(os.stat(directory).st_mode) == 0o700

    store.delete(ref, **TENANT)
    assert not store.exists(ref, **TENANT)
    with pytest.raises(BlobNotFound):
        store.get(ref, **TENANT)
    store.delete(ref, **TENANT)                        # idempotent


def test_root_mode_is_tightened_when_it_already_exists(tmp_path):
    root = tmp_path / "loose"
    root.mkdir(mode=0o755)
    LocalDiskBlobStorage(root)
    assert stat.S_IMODE(os.stat(root).st_mode) == 0o700


def test_put_never_overwrites(store):
    ref = store.put(_key(), b"first", "application/pdf")
    with pytest.raises(BlobStorageError):
        store.put(_key(), b"second", "application/pdf")
    assert store.get(ref, **TENANT) == b"first"


def test_failed_write_leaves_nothing_behind(store, tmp_path, monkeypatch):
    def _fail(_fd):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", _fail)
    with pytest.raises(BlobStorageError):
        store.put(_key(), b"data", "application/pdf")
    assert not (tmp_path / "store" / _key()).exists()


_PREFIX = tenant_prefix(ORG, CO_A)


@pytest.mark.parametrize("key", [
    "../escape.pdf",
    f"{_PREFIX}../../../../escape.pdf",
    "/etc/passwd",
    f"{_PREFIX}%2e%2e/escape.pdf",
    f"{_PREFIX}%2E%2E%2Fescape.pdf",
    f"{_PREFIX}..\\escape.pdf",
    f"{_PREFIX}a\x00.pdf",
    f"{_PREFIX}./a.pdf",
    f"{_PREFIX}/a.pdf",
    "",
])
def test_hostile_keys_are_refused(store, tmp_path, key):
    with pytest.raises(BlobAccessDenied):
        store.put(key, b"x", "application/pdf")
    for op in (store.get, store.exists, store.delete):
        with pytest.raises(BlobAccessDenied):
            op(f"local:{key}", **TENANT)
    assert list(tmp_path.rglob("*.pdf")) == []


@pytest.mark.parametrize("ref", ["", "no-scheme", "s3:org/x", "file:/etc/passwd"])
def test_foreign_ref_schemes_are_refused(store, ref):
    with pytest.raises(BlobAccessDenied):
        store.get(ref, **TENANT)


def test_a_ref_of_another_backend_is_not_supported_here(store):
    """Plan 0021 F1: an ``r2:`` ref is real data this backend can't reach, not a
    malformed ref, so it answers ``BlobNotSupported`` (viewer: "not available
    here"; nightly job: skipped)."""
    ref = f"r2:{_PREFIX}doc.pdf"
    for op in (store.get, store.exists, store.delete):
        with pytest.raises(BlobNotSupported):
            op(ref, **TENANT)
    with pytest.raises(BlobNotSupported):
        store.presigned_get_url(ref, 300, **TENANT)
    with pytest.raises(BlobAccessDenied):            # an empty key stays bad
        store.get("r2:", **TENANT)


def test_presign_issues_a_root_relative_link(tmp_path):
    """Plan 0022 AC3."""
    store = LocalDiskBlobStorage(tmp_path / "store", link_key=b"k",
                                 clock=lambda: 1797500000.7)
    ref = f"local:{_PREFIX}doc.pdf"         # the file need not exist
    url = store.presigned_get_url(ref, 300, download_name="a.pdf",
                                  content_type="application/pdf", **TENANT)
    assert url.startswith("/api/v1/originals/")
    assert read_token(b"k", url.rsplit("/", 1)[1], now=1797500000) == LinkClaims(
        ref, TENANT["org_id"], TENANT["company_id"], "application/pdf",
        "a.pdf", 1797500300)

    url = store.presigned_get_url(ref, 300, **TENANT)
    claims = read_token(b"k", url.rsplit("/", 1)[1], now=1797500000)
    assert (claims.content_type, claims.filename) == (
        "application/octet-stream", "original")


def test_presign_checks_the_ref_the_key_and_the_ttl(tmp_path, store):
    signing = LocalDiskBlobStorage(tmp_path / "signing", link_key=b"k")
    ref = f"local:{_PREFIX}doc.pdf"
    with pytest.raises(BlobNotSupported):   # no signing key
        store.presigned_get_url(ref, 300, **TENANT)
    with pytest.raises(BlobNotSupported):
        signing.presigned_get_url(f"r2:{_PREFIX}doc.pdf", 300, **TENANT)
    with pytest.raises(BlobAccessDenied):
        signing.presigned_get_url(
            ref, 300, org_id=TENANT["org_id"], company_id=uuid.uuid4())
    for ttl in (0, MAX_PRESIGN_TTL + 1):
        with pytest.raises(ValueError):
            signing.presigned_get_url(ref, ttl, **TENANT)


def test_symlinks_are_refused(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"secret")
    base = tmp_path / "store" / _PREFIX
    base.mkdir(parents=True)
    (base / "dir-link").symlink_to(outside, target_is_directory=True)
    (base / "file-link.pdf").symlink_to(outside / "secret.pdf")

    for name in ("dir-link/secret.pdf", "file-link.pdf"):
        with pytest.raises(BlobAccessDenied):
            store.get(f"local:{_PREFIX}{name}", **TENANT)
        with pytest.raises(BlobAccessDenied):
            store.delete(f"local:{_PREFIX}{name}", **TENANT)
    with pytest.raises(BlobAccessDenied):
        store.put(f"{_PREFIX}dir-link/new.pdf", b"x", "application/pdf")
    assert (outside / "secret.pdf").read_bytes() == b"secret"
    assert not (outside / "new.pdf").exists()


def test_resolved_path_check_rejects_a_shared_prefix_sibling(store, tmp_path):
    """``…/store-evil`` starts with the string ``…/store`` but is not inside it.
    Exercises the containment check on its own, behind the other two walls."""
    sibling = tmp_path / "store-evil"
    sibling.mkdir()
    with pytest.raises(BlobAccessDenied):
        store._assert_within_root(sibling / "x.pdf")
    with pytest.raises(BlobAccessDenied):
        store._assert_within_root(tmp_path / "store" / ".." / "store-evil")
    store._assert_within_root(tmp_path / "store" / "inside.pdf")


def test_another_tenant_cannot_use_a_ref(store):
    """D0.6: holding company A's ref gets company B nothing."""
    ref = store.put(_key(), b"A's invoice", "application/pdf")
    for wrong in (dict(org_id=ORG, company_id=CO_B),
                  dict(org_id=uuid.uuid4(), company_id=CO_A)):
        for op in (store.get, store.exists, store.delete):
            with pytest.raises(BlobAccessDenied):
                op(ref, **wrong)
    assert store.get(ref, **TENANT) == b"A's invoice"


def test_in_root_symlink_into_another_tenant_is_refused(store, tmp_path):
    """Stays inside the root and keeps the caller's own prefix, so only the
    symlink check stands between company B and company A's file."""
    ref_a = store.put(_key(), b"A's invoice", "application/pdf")
    prefix_b = tmp_path / "store" / tenant_prefix(ORG, CO_B)
    prefix_b.mkdir(parents=True)
    (prefix_b / "peek").symlink_to(
        (tmp_path / "store" / _key()).parent, target_is_directory=True)
    forged = f"local:{tenant_prefix(ORG, CO_B)}peek/{DOC}.pdf"
    for op in (store.get, store.delete):
        with pytest.raises(BlobAccessDenied):
            op(forged, org_id=ORG, company_id=CO_B)
    assert store.get(ref_a, **TENANT) == b"A's invoice"
