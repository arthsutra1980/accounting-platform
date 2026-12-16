"""Retention of stored originals — stamping (plan 0021 BE3, ADR-0043).

``documents.retain_until`` + ``retention_class`` are an *index* of the rules in
``app.domain.retention``. Hooks restamp a document when something that moves its
date happens (bridge, voucher create / edit / delete / post, discard, an
extraction outcome ``failed`` / ``rejected_duplicate``, re-queue, Fix &
re-check); the nightly job stamps whatever a hook missed (``stamp_pass`` — also
the backfill) and, before it deletes anything, re-derives the rule
(``confirm_due``). A hook runs in the caller's transaction and is plain DB work,
so an error in it fails the action: it is cheap and deterministic.

Entry points for the cleanup job (be-0021b):

* ``stamp_pass(retention, company_id, today=...)`` — stamp stored documents
  that have no ``retain_until`` yet (floor: today + 30).
* ``confirm_due(retention, company_id, document_id, today=...)`` — under the
  row lock, re-derive class and date; restamps and returns False when the
  document is now a hold or its date moved later, True when it may be deleted.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from app.domain import retention as rules
from app.ports.retention_repo import (RetentionContext, RetentionRepo,
                                      StampedDocument)

HOOK = "hook"
SWEEP = "sweep"


def today() -> date:
    """Today's calendar date in IST (tests freeze this)."""
    return datetime.now(rules.IST).date()


def effective_years(company_years: Optional[int], org_years: int) -> int:
    """The company's own value, else the organization's default."""
    return company_years if company_years is not None else org_years


def derive(ctx: RetentionContext,
           doc: StampedDocument) -> Optional[rules.Derived]:
    """The rule's class + date for ``doc`` under the company's settings."""
    return rules.derive(doc.facts, years=ctx.years, fy_rows=ctx.fy_rows,
                        fy_start=ctx.fy_start)


def _apply(retention: RetentionRepo, ctx: RetentionContext,
           doc: StampedDocument, *, on: date, mode: str) -> Optional[date]:
    derived = derive(ctx, doc)
    until = rules.next_stamp(doc.retain_until, derived, today=on, mode=mode)
    klass = None if derived is None else derived.retention_class
    if (until, klass) != (doc.retain_until, doc.retention_class):
        retention.stamp(doc.document_id, retain_until=until,
                        retention_class=klass)
    return until


def restamp(retention: RetentionRepo, company_id: uuid.UUID,
            document_id: uuid.UUID, *, on: Optional[date] = None,
            mode: str = HOOK) -> Optional[date]:
    """Bring one document's stamp in line with the rules and return it (None =
    hold). A date that moves earlier is softened by the 7-day grace; a first
    stamp never lands before today + 7 (``hook``) / today + 30 (``sweep``)."""
    return restamp_many(retention, company_id, [document_id], on=on,
                        mode=mode).get(document_id)


def restamp_many(retention: RetentionRepo, company_id: uuid.UUID,
                 document_ids: Iterable[uuid.UUID], *,
                 on: Optional[date] = None,
                 mode: str = HOOK) -> dict[uuid.UUID, Optional[date]]:
    ids = list(dict.fromkeys(document_ids))
    if not ids:
        return {}
    ctx = retention.context(company_id)
    if ctx is None:
        return {}
    on = on or today()
    return {d.document_id: _apply(retention, ctx, d, on=on, mode=mode)
            for d in retention.documents(ids)}


def restamp_for_voucher(retention: RetentionRepo, voucher) -> Optional[date]:
    """Hook for a voucher that was created, re-dated, deleted or posted: a
    voucher made from a document moves that document's date. Vouchers with no
    source document (manual entries) change nothing."""
    if voucher.source_document_id is None:
        return None
    return restamp(retention, voucher.company_id, voucher.source_document_id)


@dataclass(frozen=True)
class StampPassResult:
    scanned: int
    stamped: int


def stamp_pass(retention: RetentionRepo, company_id: uuid.UUID, *,
               on: Optional[date] = None,
               limit: Optional[int] = None) -> StampPassResult:
    """Stamp the company's stored documents that have no ``retain_until`` and
    classify as ``books`` / ``short`` (the backfill of pre-0021 rows and of a
    missed hook). The stamp is never earlier than ``on`` + 30 days, so nothing
    becomes due the night it is first stamped. Holds stay unstamped."""
    on = on or today()
    ctx = retention.context(company_id)
    if ctx is None:
        return StampPassResult(0, 0)
    docs = retention.company_documents(company_id, unstamped_only=True,
                                       limit=limit)
    stamped = 0
    for d in docs:
        if _apply(retention, ctx, d, on=on, mode=SWEEP) is not None:
            stamped += 1
    return StampPassResult(len(docs), stamped)


def confirm_due(retention: RetentionRepo, company_id: uuid.UUID,
                document_id: uuid.UUID, *, on: Optional[date] = None) -> bool:
    """The delete pass's check, to run with the document row locked: re-derive
    class and date from current state. If it is now a hold, or the rule date is
    later than the stamp (or there was no stamp), restamp and return False
    (skip). Otherwise keep the stamp, fix its class if it drifted and return
    whether ``retain_until <= on``. A stale stamp can therefore only delay a
    deletion, never cause an early one."""
    on = on or today()
    ctx = retention.context(company_id)
    found = retention.documents([document_id])
    if ctx is None or not found:
        return False
    doc = found[0]
    derived = derive(ctx, doc)
    if derived is None:
        if doc.retain_until is not None or doc.retention_class is not None:
            retention.stamp(document_id, retain_until=None,
                            retention_class=None)
        return False
    if doc.retain_until is None or derived.retain_until > doc.retain_until:
        _apply(retention, ctx, doc, on=on, mode=SWEEP)
        return False
    if doc.retention_class != derived.retention_class:
        retention.stamp(document_id, retain_until=doc.retain_until,
                        retention_class=derived.retention_class)
    return rules.is_due(doc.retain_until, on)




def eligible_count(retention: RetentionRepo, company_id: uuid.UUID, *,
                   years: int, on: Optional[date] = None) -> int:
    """How many of the company's ``books`` originals would be due within the
    grace window (rule date, before grace, ``<= today + 7``) under ``years``
    although their current stamp is not (AC4)."""
    on = on or today()
    ctx = retention.context(company_id)
    if ctx is None:
        return 0
    horizon = on + timedelta(days=rules.GRACE_DAYS)
    n = 0
    for d in retention.company_documents(company_id, books_only=True):
        rule = rules.retain_until(d.facts, years=years, fy_rows=ctx.fy_rows,
                                  fy_start=ctx.fy_start)
        if rule is None:
            continue
        current = d.retain_until
        if rule <= horizon and (current is None or current > horizon):
            n += 1
    return n


def recompute_company(retention: RetentionRepo, company_id: uuid.UUID, *,
                      on: Optional[date] = None) -> int:
    """After a retention-years change (already written): recompute the stamp of
    every ``books`` original of the company. A date that moves earlier is
    softened by the 7-day grace (``greatest(rule, least(old, today + 7))``);
    one that moves later (raising the years) just moves. Returns how many
    stamps changed."""
    on = on or today()
    ctx = retention.context(company_id)
    if ctx is None:
        return 0
    changed = 0
    for d in retention.company_documents(company_id, books_only=True):
        before = (d.retain_until, d.retention_class)
        until = _apply(retention, ctx, d, on=on, mode=HOOK)
        derived = derive(ctx, d)
        if (until, None if derived is None
                else derived.retention_class) != before:
            changed += 1
    return changed
