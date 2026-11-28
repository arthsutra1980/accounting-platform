"""Financial-year + monthly-period control (Phase C3.1–C3.2, ADR-0025 #6).

A financial year is divided into **12 monthly periods** (``month`` = 1..12 from
the FY start). This service:

  * **creates a FY and seeds its 12 open periods** in one unit of work
    (``create_financial_year``) — the FY-create path the plan wires period
    seeding into (C3.1);
  * **locks / unlocks** a month (``lock_period`` / ``unlock_period``) — posting
    into a locked month is refused by the posting service (C3.2) until an
    authorised role unlocks it.

Authorisation (which roles may lock/unlock) is enforced at the API layer (C4.4);
this service records *who* locked a period (``locked_by``) and leaves a clear
hook for the ``audit_logs`` row — the audit table itself is built in C4, so for
now lock/unlock takes an ``actor_user_id`` + optional ``reason`` and marks a
``TODO C4`` audit point rather than writing a row here.

Orchestrates ports only (ORM-free, P3); runs in the caller's RLS-scoped
transaction (P7).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import List, Optional

from app.domain import periods as _p
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.financial_period_repo import FinancialPeriodRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.services import audit as _audit


class PeriodError(ValueError):
    """A period cannot be locked/unlocked (unknown FY/month, or FY finally
    locked so its months may not be re-opened)."""


def create_financial_year(
        *, fy_repo: FinancialYearRepo, period_repo: FinancialPeriodRepo,
        org_id: uuid.UUID, company_id: uuid.UUID, start_date: date,
        end_date: date, label: str) -> dto.FinancialYear:
    """Create a financial year and seed its 12 **open** monthly periods (C3.1).

    This is the FY-create path: every FY comes with its month grid so posting can
    resolve a period and FY close can lock all 12. Returns the created FY.
    """
    fy = fy_repo.create(org_id=org_id, company_id=company_id,
                        start_date=start_date, end_date=end_date, label=label,
                        status=_p.FY_OPEN)
    for month in range(1, _p.MONTHS_IN_FY + 1):
        period_repo.create(org_id=org_id, company_id=company_id, fy_id=fy.id,
                           month=month, status=_p.PERIOD_OPEN)
    return fy


def seed_periods(*, period_repo: FinancialPeriodRepo, fy: dto.FinancialYear
                 ) -> List[dto.FinancialPeriod]:
    """Idempotently ensure a FY has its 12 open periods (``ensure`` find-or-
    create). For a FY created before this path existed, or defensive callers."""
    return [period_repo.ensure(org_id=fy.org_id, company_id=fy.company_id,
                               fy_id=fy.id, month=month)
            for month in range(1, _p.MONTHS_IN_FY + 1)]


def _resolve(period_repo: FinancialPeriodRepo, fy: dto.FinancialYear,
             month: int) -> dto.FinancialPeriod:
    period = period_repo.ensure(org_id=fy.org_id, company_id=fy.company_id,
                                fy_id=fy.id, month=month)
    return period


def lock_period(*, fy_repo: FinancialYearRepo, period_repo: FinancialPeriodRepo,
                fy_id: uuid.UUID, month: int,
                actor_user_id: Optional[uuid.UUID] = None,
                reason: Optional[str] = None,
                locked_at: Optional[datetime] = None,
                audit_repo: Optional[AuditLogRepo] = None
                ) -> dto.FinancialPeriod:
    """Lock a monthly period (ADR-0025 #6). Postings into it are then refused.
    When ``audit_repo`` is given, writes one ``period.lock`` audit row (C4.3)."""
    fy = fy_repo.get(fy_id)
    if fy is None:
        raise PeriodError(f"financial year {fy_id} not found")
    period = _resolve(period_repo, fy, month)
    locked = period_repo.set_status(
        period.id, status=_p.PERIOD_LOCKED, locked_by=actor_user_id,
        locked_at=locked_at or datetime.now(timezone.utc))
    if audit_repo is not None:
        audit_repo.record(
            org_id=fy.org_id, company_id=fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_PERIOD,
            entity_id=period.id, action=_audit.ACTION_PERIOD_LOCK,
            before=_audit.period_snapshot(period),
            after=_audit.period_snapshot(locked), reason=reason)
    return locked


def unlock_period(*, fy_repo: FinancialYearRepo,
                  period_repo: FinancialPeriodRepo, fy_id: uuid.UUID, month: int,
                  actor_user_id: Optional[uuid.UUID] = None,
                  reason: Optional[str] = None,
                  audit_repo: Optional[AuditLogRepo] = None
                  ) -> dto.FinancialPeriod:
    """Unlock a monthly period so an authorised correction can be posted
    (ADR-0025 #6). Refused once the FY is **finally locked** (``FY_LOCKED``) —
    a finally-locked year's months stay fixed. When ``audit_repo`` is given,
    writes one ``period.unlock`` audit row (C4.3)."""
    fy = fy_repo.get(fy_id)
    if fy is None:
        raise PeriodError(f"financial year {fy_id} not found")
    if fy.status == _p.FY_LOCKED:
        raise PeriodError(
            f"financial year {fy.label} is finally locked; its periods cannot "
            f"be unlocked (ADR-0025 #6)")
    period = _resolve(period_repo, fy, month)
    unlocked = period_repo.set_status(period.id, status=_p.PERIOD_OPEN)
    if audit_repo is not None:
        audit_repo.record(
            org_id=fy.org_id, company_id=fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_PERIOD,
            entity_id=period.id, action=_audit.ACTION_PERIOD_UNLOCK,
            before=_audit.period_snapshot(period),
            after=_audit.period_snapshot(unlocked), reason=reason)
    return unlocked
