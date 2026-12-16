"""``BlobStorage`` on the local filesystem (ADR-0022).

**Development / single-node only.** Objects live on one machine's disk: they are
not replicated, not shared between instances, and are lost with an ephemeral
container filesystem. A deployment that must keep originals needs a durable
volume (single instance) or the R2 adapter (``r2.py``). Its "presigned URL"
is a signed link to the API's own ``/api/v1/originals/{token}`` route (ADR-0045),
issued only when the adapter is given a signing key.

The root must sit outside any web root; it is held at mode 0700 and objects are
written 0600. A key is accepted only if it passes three independent checks: its
spelling (plain ``/``-separated segments), no symlink anywhere below the root,
and the resolved path still lying inside the resolved root.
"""
from __future__ import annotations

import os
import stat
import time
import uuid
from pathlib import Path
from typing import Callable

from app.adapters.storage.signed_links import make_token
from app.ports.blob_storage import (MAX_PRESIGN_TTL, BlobAccessDenied,
                                    BlobNotFound, BlobNotSupported,
                                    BlobStorageError, is_safe_key, key_of_ref,
                                    tenant_prefix)

SCHEME = "local"
LINK_PATH = "/api/v1/originals/"          # served by app.api.originals


class LocalDiskBlobStorage:
    def __init__(self, root: str | os.PathLike, *,
                 link_key: bytes | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._link_key = link_key
        self._clock = clock
        path = Path(root).expanduser()
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path, 0o700)       # mkdir's mode is umask-filtered / skipped
        self._root = path.resolve()

    # --- path safety --------------------------------------------------------
    def _assert_within_root(self, path: Path) -> None:
        # Component-wise comparison: "/data/store-evil" is not inside
        # "/data/store", although it shares the string prefix.
        if not path.resolve().is_relative_to(self._root):
            raise BlobAccessDenied("blob path escapes the storage root")

    def _path(self, key: str) -> Path:
        if not is_safe_key(key):
            raise BlobAccessDenied(f"invalid blob key {key!r}")
        current = self._root
        for segment in key.split("/"):
            current = current / segment
            if current.is_symlink():
                raise BlobAccessDenied("blob path crosses a symlink")
        self._assert_within_root(current)
        return current

    def _path_for_ref(self, ref: str, org_id: uuid.UUID,
                      company_id: uuid.UUID) -> Path:
        key = key_of_ref(ref, SCHEME)
        path = self._path(key)
        if not key.startswith(tenant_prefix(org_id, company_id)):
            raise BlobAccessDenied("blob ref belongs to another tenant")
        return path

    # --- port ---------------------------------------------------------------
    def put(self, key: str, data: bytes, content_type: str) -> str:
        path = self._path(key)
        try:
            parent = self._root
            for segment in path.relative_to(self._root).parts[:-1]:
                parent = parent / segment
                parent.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | os.O_NOFOLLOW, 0o600)
        except OSError as exc:      # includes "already exists": never overwrite
            raise BlobStorageError(f"could not create blob: {exc}") from exc
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            path.unlink(missing_ok=True)        # no half-written object
            raise BlobStorageError(f"could not write blob: {exc}") from exc
        return f"{SCHEME}:{key}"

    def get(self, ref: str, *, org_id: uuid.UUID,
            company_id: uuid.UUID) -> bytes:
        path = self._path_for_ref(ref, org_id, company_id)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                return handle.read()
        except FileNotFoundError as exc:
            raise BlobNotFound("blob not found") from exc
        except OSError as exc:
            raise BlobStorageError(f"could not read blob: {exc}") from exc

    def exists(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> bool:
        path = self._path_for_ref(ref, org_id, company_id)
        try:
            return stat.S_ISREG(os.lstat(path).st_mode)
        except FileNotFoundError:
            return False

    def delete(self, ref: str, *, org_id: uuid.UUID,
               company_id: uuid.UUID) -> None:
        path = self._path_for_ref(ref, org_id, company_id)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise BlobStorageError(f"could not delete blob: {exc}") from exc

    def presigned_get_url(self, ref: str, ttl: int, *, org_id: uuid.UUID,
                          company_id: uuid.UUID,
                          download_name: str | None = None,
                          content_type: str | None = None) -> str:
        """A root-relative link to the API route that streams the file, valid
        for ``ttl`` seconds; the client resolves it against its API base.
        ``BlobNotSupported`` without a signing key. Like R2, signing does not
        check that the file exists."""
        self._path_for_ref(ref, org_id, company_id)
        if self._link_key is None:
            raise BlobNotSupported("local disk storage has no link signing key")
        if not 0 < ttl <= MAX_PRESIGN_TTL:
            raise ValueError(f"ttl must be 1..{MAX_PRESIGN_TTL} seconds")
        return LINK_PATH + make_token(
            self._link_key, ref=ref, org_id=org_id, company_id=company_id,
            content_type=content_type or "application/octet-stream",
            filename=download_name or "original",
            expires_at=int(self._clock()) + ttl)
