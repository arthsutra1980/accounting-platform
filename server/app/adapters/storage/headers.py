"""HTTP response headers shared by the ways an original is served."""
from __future__ import annotations

from urllib.parse import quote


def content_disposition(filename: str) -> str:
    """``inline`` under ``filename`` (plan 0021 AC1): an ASCII-safe
    ``filename="…"`` (quotes, backslashes, control and non-ASCII characters
    replaced) plus the RFC 5987 ``filename*`` carrying the real name."""
    name = filename.replace("\r", "").replace("\n", "")
    ascii_name = "".join(
        "_" if (ord(c) < 32 or ord(c) > 126) else c
        for c in name.replace('"', "").replace("\\", "")).strip() or "original"
    return (f'inline; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(name or 'original', safe='')}")
