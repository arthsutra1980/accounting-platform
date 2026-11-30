"""Background worker: ``python -m app.worker`` (ADR-0023, ``queue: redis``).

Consumes the extraction queue on the dedicated queue Redis (``QUEUE_REDIS_URL``)
and dispatches each job by name to its registered handler. Handlers are
registered at the composition root (``deps.get_job_registry``). With
``queue: inline`` jobs run inside the API process and no worker is needed.

On Linux (production) RQ's normal ``Worker`` forks a work-horse per job. On
macOS it uses ``SimpleWorker``, which runs jobs in-process: Apple's networking
stack is not fork-safe once the parent has used it (connecting to Redis), so a
forked child segfaults on its first DNS lookup. The trade-off is that a job
that crashes the process takes the worker down with it, so restart it.
"""
from __future__ import annotations

import logging
import sys
from typing import Any, Mapping

from app import deps
from app.adapters.task_queue.rq_queue import make_rq_queue

logger = logging.getLogger(__name__)


def run_job(job_name: str, payload: Mapping[str, Any]) -> None:
    """What RQ executes for every job ``RqTaskQueue`` enqueues."""
    deps.get_job_registry().dispatch(job_name, payload)


def _worker_class(platform: str) -> type:
    """RQ worker class for ``platform`` (a ``sys.platform`` value): in-process
    ``SimpleWorker`` on macOS (forked children crash on DNS), forking
    ``Worker`` elsewhere."""
    from rq import SimpleWorker, Worker
    return SimpleWorker if platform == "darwin" else Worker


def main() -> None:
    """Consume jobs until stopped. On SIGINT/SIGTERM, RQ finishes the current
    job and exits."""
    logging.basicConfig(level=logging.INFO)
    worker_class = _worker_class(sys.platform)
    if sys.platform == "darwin":
        logger.info("using %s: macOS is not fork-safe after network use, "
                    "so jobs run in-process", worker_class.__name__)
    else:
        logger.info("using %s: one forked work-horse per job",
                    worker_class.__name__)
    connection = deps.get_queue_redis()
    # The scheduler is what re-queues a failed job after its retry delay.
    worker_class([make_rq_queue(connection)],
                 connection=connection).work(with_scheduler=True)


if __name__ == "__main__":
    main()
