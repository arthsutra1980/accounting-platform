"""Port: hand work to a background worker (ADR-0023).

Callers enqueue a *job name* plus a JSON-safe payload and depend only on this
Protocol; which mechanism carries the job is chosen in ``deps.py`` by the
``queue`` setting (P3): ``InlineTaskQueue`` runs it in-process, ``RqTaskQueue``
hands it to a worker (``python -m app.worker``) through a queue Redis.

The consuming side is the other half of the contract: whatever runs a job looks
its name up among the registered ``JobHandler``s and calls that handler with the
payload. A payload may cross a process boundary, so it carries ids and refs as
strings — never live objects, file bytes or secrets.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Protocol, TypedDict

# Read an uploaded document into invoices (plan 0007).
EXTRACT_DOCUMENT_JOB = "extract_document"

# A failing job is retried this many times, then dead-lettered.
MAX_RETRIES = 3


class ExtractDocumentPayload(TypedDict):
    """Payload of ``EXTRACT_DOCUMENT_JOB``. Ids are stringified UUIDs."""

    document_id: str
    org_id: str
    company_id: str
    storage_ref: str


JobHandler = Callable[[Mapping[str, Any]], None]


class TaskQueue(Protocol):
    def enqueue(self, job_name: str, payload: Mapping[str, Any]) -> None:
        """Submit ``job_name`` to be run with ``payload``. Returning means the
        job was accepted, not that it ran or succeeded."""
        ...
