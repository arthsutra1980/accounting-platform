"""Sweep lost extraction jobs: ``python -m app.requeue_stale`` (plan 0007).

Run it on a schedule (e.g. cron, every few minutes) wherever the API or worker
runs. With ``queue: inline`` the recovered jobs run inside this command.
"""
from __future__ import annotations

import logging

from app import deps


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    count = deps.requeue_stale_extractions()
    logging.getLogger(__name__).info("re-enqueued %s stale extraction(s)", count)


if __name__ == "__main__":
    main()
