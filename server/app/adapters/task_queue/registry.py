"""Job name → handler: what both the inline adapter and the worker dispatch on."""
from __future__ import annotations

from typing import Any, Dict, Mapping

from app.ports.task_queue import JobHandler


class UnknownJob(LookupError):
    """No handler is registered under that job name."""


class HandlerRegistry:
    def __init__(self) -> None:
        self._handlers: Dict[str, JobHandler] = {}

    def register(self, job_name: str, handler: JobHandler) -> None:
        self._handlers[job_name] = handler

    def dispatch(self, job_name: str, payload: Mapping[str, Any]) -> None:
        """Run the handler for ``job_name``. Whatever it raises propagates, so
        the queue mechanism can count the attempt as failed."""
        handler = self._handlers.get(job_name)
        if handler is None:
            raise UnknownJob(f"no handler registered for job {job_name!r}")
        handler(payload)
