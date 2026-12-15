"""Delete expired stored originals: ``python -m app.cleanup_originals`` (plan 0021).

Run it nightly (21:30 UTC = 03:00 IST) wherever the API runs, with the same
environment. It first stamps documents that lack a ``retain_until`` (also the
backfill), then deletes the objects whose date has come, company by company
under RLS, and records each deletion in the audit trail. Exit code 1 when a
deletion failed (so the scheduler shows red); 0 otherwise, also when another
run holds the lock.

    --dry-run     write and delete nothing; print what a run would do
    --stamp-only  only the stamp pass (the backfill after the migration)
    --as-of DATE  act as if today were DATE (YYYY-MM-DD; default today in IST)
    --batch N     documents per commit (default 200)
    --max N       stop after N documents examined by the delete pass (50000)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from typing import Optional, Sequence

from app import deps
from app.services import original_cleanup

_log = logging.getLogger(__name__)


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app.cleanup_originals",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--stamp-only", action="store_true")
    p.add_argument("--as-of", type=date.fromisoformat, metavar="YYYY-MM-DD")
    p.add_argument("--batch", type=_positive,
                   default=original_cleanup.DEFAULT_BATCH)
    p.add_argument("--max", type=_positive, dest="max_documents",
                   default=original_cleanup.DEFAULT_MAX)
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO)
    args = parse_args(argv)
    summary = deps.cleanup_originals(
        as_of=args.as_of, dry_run=args.dry_run, stamp_only=args.stamp_only,
        batch=args.batch, max_documents=args.max_documents)
    if summary is None:
        _log.info("cleanup_originals: another run is in progress; nothing done")
        return 0
    _log.info(summary.line())
    return 1 if summary.failed else 0


if __name__ == "__main__":
    sys.exit(main())
