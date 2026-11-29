"""``TaskQueue`` that runs each job synchronously, in-process, on enqueue.

The dev/test default: no Redis, no worker. A failing job is retried
``MAX_RETRIES`` times straight away (no delays); there is no dead-letter store,
and the last attempt's exception reaches the caller of ``enqueue``.
"""
from __future__ import annotations

from typing import Any, Mapping

from app.ports.task_queue import MAX_RETRIES

from .registry import HandlerRegistry, UnknownJob


class InlineTaskQueue:
    def __init__(self, registry: HandlerRegistry) -> None:
        self._registry = registry

    def enqueue(self, job_name: str, payload: Mapping[str, Any]) -> None:
        for retries_left in range(MAX_RETRIES, -1, -1):
            try:
                self._registry.dispatch(job_name, dict(payload))
                return
            except UnknownJob:
                raise
            except Exception:
                if not retries_left:
                    raise
