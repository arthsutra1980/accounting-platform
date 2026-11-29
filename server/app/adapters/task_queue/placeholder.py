"""Stand-in for the extraction job until plan 0007 Phase D writes it.

It only logs: it reads no bytes and changes no document."""
from __future__ import annotations

import logging
from typing import Any, Mapping

_log = logging.getLogger(__name__)


def placeholder_extract_document(payload: Mapping[str, Any]) -> None:
    _log.warning("extraction job handler not implemented yet; document %s was "
                 "not processed", payload.get("document_id"))
