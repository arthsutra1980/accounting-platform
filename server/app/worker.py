"""Background worker: ``python -m app.worker`` (ADR-0023, ``queue: redis``).

Consumes the extraction queue on the dedicated queue Redis (``QUEUE_REDIS_URL``)
and dispatches each job by name to its registered handler. Handlers are
registered at the composition root (``deps.get_job_registry``). With
``queue: inline`` jobs run inside the API process and no worker is needed.
"""
from __future__ import annotations

from typing import Any, Mapping

from app import deps
from app.adapters.task_queue.rq_queue import make_rq_queue


def run_job(job_name: str, payload: Mapping[str, Any]) -> None:
    """What RQ executes for every job ``RqTaskQueue`` enqueues."""
    deps.get_job_registry().dispatch(job_name, payload)


def main() -> None:
    """Consume jobs until stopped. On SIGINT/SIGTERM, RQ finishes the current
    job and exits."""
    from rq import Worker
    connection = deps.get_queue_redis()
    # The scheduler is what re-queues a failed job after its retry delay.
    Worker([make_rq_queue(connection)],
           connection=connection).work(with_scheduler=True)


if __name__ == "__main__":
    main()
