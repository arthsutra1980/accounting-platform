"""``TaskQueue`` over RQ (ADR-0023).

RQ workers block on Redis (BRPOP), which needs a persistent TCP connection, so
the queue gets a **dedicated** Redis (``QUEUE_REDIS_URL``) rather than the
HTTP-first one that may hold sessions. If no such Redis can be run, the
documented fallback is a Postgres ``FOR UPDATE SKIP LOCKED`` adapter behind the
same port (not built).

A job that raises is retried ``MAX_RETRIES`` times. After the last attempt RQ
keeps it in the queue's ``FailedJobRegistry`` — the dead-letter — for
``FAILURE_TTL_SECONDS``. The delays between attempts are served by RQ's
scheduler, so the worker must run with it (``app.worker`` does).

``rq`` is imported only inside functions: an inline deployment never loads it.
"""
from __future__ import annotations

from typing import Any, Mapping

EXTRACTION_QUEUE_NAME = "extraction"
# The function RQ calls in the worker, by import path; it dispatches on job name.
WORKER_ENTRY_POINT = "app.worker.run_job"
MAX_RETRIES = 3
RETRY_INTERVALS_SECONDS = [10, 60, 300]
FAILURE_TTL_SECONDS = 60 * 60 * 24 * 14


class RqTaskQueue:
    def __init__(self, queue) -> None:
        """``queue`` is an ``rq.Queue`` (see ``make_rq_queue``)."""
        self._queue = queue

    def enqueue(self, job_name: str, payload: Mapping[str, Any]) -> None:
        from rq import Retry
        self._queue.enqueue(
            WORKER_ENTRY_POINT, job_name, dict(payload),
            retry=Retry(max=MAX_RETRIES, interval=list(RETRY_INTERVALS_SECONDS)),
            failure_ttl=FAILURE_TTL_SECONDS)


def make_rq_queue(connection):
    """The extraction queue on ``connection``, a Redis client that returns bytes
    (RQ stores binary job data, so no ``decode_responses``)."""
    from rq import Queue
    return Queue(EXTRACTION_QUEUE_NAME, connection=connection)
