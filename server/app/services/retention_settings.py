"""Retention settings: the company's years and the org default (plan 0021 BE4,
AC3–AC6, ADR-0043).

Raw-body validation with curated messages, one ``eligible_count`` shared by
preview and PATCH, the 409 ``confirm_lower`` rule, the audit rows. The caller
checks the permission (``retention:manage``, org-scoped only) and opens the
transaction; this module stays ORM-free (P3).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from app.domain import retention as rules
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.retention_repo import RetentionRepo
from app.services import document_retention

ENTITY_COMPANY = "company"
ENTITY_ORG = "organization"
ACTION_COMPANY = "company.retention_update"
ACTION_ORG = "org.retention_update"

COMPANY_CHOICE_MESSAGE = "Choose 8, 10 or 12 years, or the organization default."
ORG_CHOICE_MESSAGE = "Choose 8, 10 or 12 years."

# Switches the caller's RLS context to one company of the org (org routes).
EnterCompany = Callable[[uuid.UUID], None]


class RetentionInputError(ValueError):
    """The body is not a valid choice (422, message is user-safe)."""


class ConfirmLower(Exception):
    """Lowering would make ``eligible_count`` originals eligible and the caller
    did not confirm that count (409 ``confirm_lower``)."""

    def __init__(self, eligible_count: int, not_before: date):
        self.eligible_count = eligible_count
        self.delete_not_before = not_before
        noun = ("stored original would" if eligible_count == 1
                else "stored originals would")
        self.message = (f"{eligible_count} {noun} become eligible for "
                        f"deletion on or after "
                        f"{rules.format_day(not_before)}. Confirm to "
                        f"continue.")
        super().__init__(self.message)


def _is_count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_body(body: Any, *, allow_null: bool, allow_confirm: bool
               ) -> Tuple[Optional[int], Optional[int]]:
    """``(years, confirm_eligible_count)`` from a raw body. ``years`` is
    required (``None`` only where ``allow_null``); unknown keys, non-integer
    values and values outside 8 / 10 / 12 are refused."""
    message = COMPANY_CHOICE_MESSAGE if allow_null else ORG_CHOICE_MESSAGE
    if not isinstance(body, Mapping):
        raise RetentionInputError(message)
    allowed = {"years"} | ({"confirm_eligible_count"} if allow_confirm
                           else set())
    if set(body) - allowed or "years" not in body:
        raise RetentionInputError(message)
    years = body["years"]
    if years is None:
        if not allow_null:
            raise RetentionInputError(message)
    elif not _is_count(years) or years not in rules.CHOICES:
        raise RetentionInputError(message)
    confirm = body.get("confirm_eligible_count")
    if confirm is not None and (not _is_count(confirm) or confirm < 0):
        raise RetentionInputError(message)
    return years, confirm


def delete_not_before(on: date) -> date:
    return on + timedelta(days=rules.GRACE_DAYS)


# --- company (AC3–AC5) -------------------------------------------------------
def company_view(retention: RetentionRepo, company_id: uuid.UUID, *,
                 can_edit: bool) -> Optional[dict]:
    """AC3."""
    ctx = retention.context(company_id)
    if ctx is None:
        return None
    return {"years": ctx.years, "inherited": ctx.company_years is None,
            "org_default_years": ctx.org_years,
            "choices": list(rules.CHOICES),
            "short_retention_days": rules.SHORT_DAYS,
            "grace_days": rules.GRACE_DAYS, "can_edit": can_edit}


@dataclass(frozen=True)
class Preview:
    years_after: int
    lowering: bool
    eligible_count: int
    delete_not_before: date

    def as_dict(self) -> dict:
        return {"years_after": self.years_after, "lowering": self.lowering,
                "eligible_count": self.eligible_count,
                "delete_not_before": self.delete_not_before.isoformat()}


def preview_company(retention: RetentionRepo, company_id: uuid.UUID,
                    years: Optional[int], *, on: Optional[date] = None
                    ) -> Preview:
    """AC4: what choosing ``years`` (None = the org default) would do."""
    on = on or document_retention.today()
    ctx = retention.context(company_id)
    if ctx is None:
        raise LookupError(f"company {company_id} not found")
    after = years if years is not None else ctx.org_years
    lowering = after < ctx.years
    eligible = (document_retention.eligible_count(
        retention, company_id, years=after, on=on) if lowering else 0)
    return Preview(after, lowering, eligible, delete_not_before(on))


def update_company(retention: RetentionRepo, company_id: uuid.UUID,
                   years: Optional[int], confirm: Optional[int], *,
                   audit_repo: AuditLogRepo, actor_user_id: Optional[uuid.UUID],
                   on: Optional[date] = None) -> bool:
    """AC5. Returns False when nothing changed (nothing written, no audit).
    Raises ``ConfirmLower`` until a lowering that makes originals eligible is
    confirmed with the current count."""
    on = on or document_retention.today()
    ctx = retention.context(company_id)
    if ctx is None:
        raise LookupError(f"company {company_id} not found")
    inherited_now = ctx.company_years is None
    if (years if years is not None else ctx.org_years) == ctx.years and (
            years is None) == inherited_now:
        return False
    pv = preview_company(retention, company_id, years, on=on)
    if pv.lowering and pv.eligible_count > 0 and confirm != pv.eligible_count:
        raise ConfirmLower(pv.eligible_count, pv.delete_not_before)
    retention.set_company_years(company_id, years)
    document_retention.recompute_company(retention, company_id, on=on)
    audit_repo.record(
        org_id=ctx.org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_COMPANY, entity_id=company_id,
        action=ACTION_COMPANY,
        before={"years": ctx.years, "inherited": inherited_now},
        after={"years": pv.years_after, "inherited": years is None,
               "eligible_count": pv.eligible_count,
               "delete_not_before": pv.delete_not_before.isoformat()})
    return True


# --- organization default (AC6) ----------------------------------------------
def org_view(retention: RetentionRepo, org_id: uuid.UUID, org_years: int, *,
             can_edit: bool) -> dict:
    return {"years": org_years, "choices": list(rules.CHOICES),
            "can_edit": can_edit,
            "following_companies": len(retention.following_company_ids(org_id))}


def preview_org(retention: RetentionRepo, org_id: uuid.UUID, org_years: int,
                years: int, enter: EnterCompany, *,
                on: Optional[date] = None) -> Tuple[Preview, Dict[uuid.UUID, int]]:
    """AC6 preview: ``eligible_count`` summed over the companies that follow
    the org default (each read under its own RLS context). The per-company
    counts come back too, for the audit rows."""
    on = on or document_retention.today()
    lowering = years < org_years
    per: Dict[uuid.UUID, int] = {}
    if lowering:
        for cid in retention.following_company_ids(org_id):
            enter(cid)
            per[cid] = document_retention.eligible_count(
                retention, cid, years=years, on=on)
    return (Preview(years, lowering, sum(per.values()), delete_not_before(on)),
            per)


def update_org(retention: RetentionRepo, org_id: uuid.UUID, org_years: int,
               years: int, confirm: Optional[int], *,
               company_ids: List[uuid.UUID], enter: EnterCompany,
               audit_repo: AuditLogRepo, actor_user_id: Optional[uuid.UUID],
               on: Optional[date] = None) -> bool:
    """AC6 PATCH. ``company_ids`` is every company of the org (one audit row
    each). Only the companies following the default are recomputed. Returns
    False when nothing changed."""
    on = on or document_retention.today()
    if years == org_years:
        return False
    following = retention.following_company_ids(org_id)
    pv, per = preview_org(retention, org_id, org_years, years, enter, on=on)
    if pv.lowering and pv.eligible_count > 0 and confirm != pv.eligible_count:
        raise ConfirmLower(pv.eligible_count, pv.delete_not_before)
    retention.set_org_years(org_id, years)
    for cid in following:
        enter(cid)
        document_retention.recompute_company(retention, cid, on=on)
    for cid in company_ids:
        enter(cid)
        audit_repo.record(
            org_id=org_id, company_id=cid, actor_user_id=actor_user_id,
            entity_type=ENTITY_ORG, entity_id=org_id, action=ACTION_ORG,
            before={"years": org_years},
            after={"years": years, "eligible_count": per.get(cid, 0)})
    return True
