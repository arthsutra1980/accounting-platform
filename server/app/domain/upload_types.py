"""What an uploaded file really is, judged from its bytes (plan 0005, D0.5).

Pure and stdlib-only. The client's filename and ``Content-Type`` header are
never consulted: the sniffed type decides what is accepted, what extension the
storage key gets and what ``documents.content_type`` records.

An ``.xlsx`` is a zip of XML, so it also gets an archive check before any
spreadsheet library opens it.
"""
from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass
from typing import Optional
from xml.parsers import expat


@dataclass(frozen=True)
class FileType:
    ext: str
    content_type: str


PDF = FileType("pdf", "application/pdf")
PNG = FileType("png", "image/png")
JPG = FileType("jpg", "image/jpeg")
XLSX = FileType(
    "xlsx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

ALLOWED_EXTENSIONS = frozenset(t.ext for t in (PDF, PNG, JPG, XLSX))

_MAGIC = ((b"%PDF-", PDF), (b"\x89PNG\r\n\x1a\n", PNG), (b"\xff\xd8\xff", JPG))


def sniff(data: bytes) -> Optional[FileType]:
    """The allowlisted type of ``data``, or None."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return kind
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except Exception:  # noqa: BLE001 - any unreadable zip is not an xlsx
            return None
        if {"[Content_Types].xml", "xl/workbook.xml"} <= names:
            return XLSX
    return None


# --- xlsx archive guard ------------------------------------------------------
MAX_ZIP_ENTRIES = 1000
MAX_COMPRESSION_RATIO = 100
# Below this uncompressed size a high ratio is harmless (tiny repetitive parts).
_RATIO_FLOOR_BYTES = 10 * 1024 * 1024


class UnsafeWorkbook(ValueError):
    """The workbook is a decompression bomb, or carries XML we refuse to parse."""


class _ReachedRoot(Exception):
    """Stop parsing: a DTD can only precede the root element."""


def _reject_dtd(*_args) -> None:
    raise UnsafeWorkbook("workbook XML declares a DTD or entities")


def _reached_root(*_args) -> None:
    raise _ReachedRoot


def _check_no_dtd(stream) -> None:
    """Refuse a DOCTYPE (entity expansion / external entities) in one part.

    Uses expat, the parser openpyxl itself runs on, so every encoding it can
    read is covered. A part that is not XML fails to parse and is left alone.
    """
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _reject_dtd
    parser.EntityDeclHandler = _reject_dtd
    parser.StartElementHandler = _reached_root
    try:
        while chunk := stream.read(64 * 1024):
            parser.Parse(chunk, False)
    except (_ReachedRoot, expat.ExpatError, LookupError):
        return


def check_workbook(data: bytes, *, max_uncompressed_bytes: int) -> None:
    """Raise ``UnsafeWorkbook`` unless the archive is safe to hand to openpyxl.

    The sizes are the ones declared in the zip directory. ``zipfile`` never
    yields more than an entry's declared size, so a lying header truncates the
    entry rather than getting past the limit; other compression methods lack
    that bound per chunk and are refused.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_ENTRIES:
                raise UnsafeWorkbook("workbook has too many parts")
            if any(e.compress_type not in (zipfile.ZIP_STORED,
                                           zipfile.ZIP_DEFLATED)
                   for e in entries):
                raise UnsafeWorkbook("workbook uses an unsupported compression")
            total = sum(e.file_size for e in entries)
            packed = sum(e.compress_size for e in entries)
            if total > max_uncompressed_bytes:
                raise UnsafeWorkbook("workbook is too large when uncompressed")
            if (total > _RATIO_FLOOR_BYTES
                    and total > packed * MAX_COMPRESSION_RATIO):
                raise UnsafeWorkbook("workbook compression ratio is implausible")
            for entry in entries:
                with archive.open(entry) as stream:
                    _check_no_dtd(stream)
    except UnsafeWorkbook:
        raise
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError,
            NotImplementedError) as exc:     # corrupt or encrypted
        raise UnsafeWorkbook(f"workbook archive is unreadable: {exc}") from exc
