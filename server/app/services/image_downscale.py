"""Shrink a stored phone photo of an invoice (plan 0021 BE6, ADR-0044).

Runs only **after** the reading is stored — Vision rasterises at 400 DPI and
drops small glyphs below that, so the reader must see the upload as it came.
Pure bytes in / bytes out (Pillow only; no storage, no database).
"""
from __future__ import annotations

import io
import warnings
from typing import Optional

from PIL import Image, ImageOps

KEEP_AT_MOST = 0.8        # keep the copy only if it is <= 80 % of the original
JPEG_QUALITY = 82

IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})


def downscale(data: bytes, *, max_edge: int,
              min_bytes: int) -> Optional[bytes]:
    """A smaller JPEG of ``data`` (EXIF-rotated, long edge <= ``max_edge``, no
    metadata), or None when the image is already small enough, the copy would
    not be at least 20 % smaller, or the bytes are not a readable image.
    A decompression bomb raises ``Image.DecompressionBombError`` (Pillow's
    default pixel cap stays in force); callers treat any exception as "keep the
    original"."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as image:
            if max(image.size) <= max_edge and len(data) <= min_bytes:
                return None
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "PA") or (
                    image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                image = flat
            else:
                image = image.convert("RGB")
            image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True,
                       progressive=True)
    smaller = out.getvalue()
    return smaller if len(smaller) <= KEEP_AT_MOST * len(data) else None
