"""``TaskQueue`` that runs each job synchronously, in-process, on enqueue.

The dev/test default: no Redis, no worker. There are no retries and no
dead-letter; a handler's exception reaches the caller of ``enqueue``.
"""
from __future__ import annotations

from typing import Any, Mapping

from .registry import HandlerRegistry


class InlineTaskQueue:
    def __init__(self, registry: HandlerRegistry) -> None:
        self._registry = registry

    def enqueue(self, job_name: str, payload: Mapping[str, Any]) -> None:
        self._registry.dispatch(job_name, dict(payload))
