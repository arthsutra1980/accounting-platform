"""Stuck and failed OCR jobs across tenants, and their manual retry (plan 0023
AC5 Phase B). Documents are tenant data: they are read company by company,
each under its own RLS context, exactly like the stale sweep. ORM-free (P3).
"""
from __future__ import annotations

from datetime import timedelta
from typing import List, Optional

from app.domain import document_status
from app.services import extraction_job

STATES = ("stuck", "failed", "all_open")
CAP = 500
# what a platform admin may send back to the queue
REQUEUEABLE = frozenset({document_status.QUEUED, document_status.PROCESSING,
                         document_status.FAILED})


def _error_code(reading) -> Optional[str]:
    """The code a ``failed`` document was stamped with, if its reading has one."""
    try:
        return reading["invoices"][0]["exceptions"][0]["code"]
    except (KeyError, IndexError, TypeError):
        return None


def list_jobs(*, work: extraction_job.UnitOfWork, companies: List[dict],
              state: str, cap: int = CAP,
              stale_after: timedelta = extraction_job.STALE_AFTER) -> dict:
    """``companies`` are ``AdminReadRepo.companies`` rows. Longest idle first,
    at most ``cap`` rows; ``capped`` says more were left out."""
    rows: List[dict] = []
    for company in companies:
        with work(company["org_id"], company["company_id"]) as repos:
            found = repos.docs.list_jobs(
                company["company_id"], stuck=state != "failed",
                failed=state != "stuck", stale_after=stale_after,
                limit=cap + 1)
        for document, updated_at, idle in found:
            rows.append({
                "document_id": str(document.id),
                "org_id": str(company["org_id"]),
                "org_name": company["org_name"],
                "org_status": company["org_status"],
                "company_id": str(company["company_id"]),
                "company_name": company["company_name"],
                "filename": document.filename, "status": document.status,
                "extraction_attempts": document.extraction_attempts,
                "updated_at": updated_at.isoformat(),
                "idle_for_seconds": idle,
                "last_error_code": _error_code(document.extraction_json)})
        rows.sort(key=lambda r: (-r["idle_for_seconds"], r["document_id"]))
        del rows[cap + 1:]                      # never hold more than needed
    return {"items": rows[:cap], "capped": len(rows) > cap}
