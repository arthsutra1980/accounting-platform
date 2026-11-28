"""Audit-snapshot helpers for the engine services (Phase C4.3).

The engine services record an ``audit_logs`` row on every state-changing action
(post / cancel / reverse / period lock+unlock / FY close). These helpers build
the compact, **JSON-serialisable** before/after snapshots those rows carry —
Decimals, dates and UUIDs rendered as strings so they drop straight into the
JSONB columns. Kept separate (and ORM-free, P3) so each service writes a
consistent snapshot rather than hand-rolling one.

Entity-type constants name the audited row's table; action constants name the
engine verb (stored in ``audit_logs.action``).
"""
from __future__ import annotations

from decimal import Decimal

from app.domain.money import ZERO, quantize_money
from app.ports import dto

# Entity types (audit_logs.entity_type).
ENTITY_VOUCHER = "voucher"
ENTITY_PERIOD = "financial_period"
ENTITY_FY = "financial_year"

# Actions (audit_logs.action).
ACTION_POST = "voucher.post"
ACTION_CANCEL = "voucher.cancel"
ACTION_REVERSE = "voucher.reverse"
ACTION_PERIOD_LOCK = "period.lock"
ACTION_PERIOD_UNLOCK = "period.unlock"
ACTION_FY_CLOSE = "fy.close"
ACTION_FY_LOCK = "fy.lock"
ACTION_FY_OPENING_REGEN = "fy.opening.regenerate"


def _str(value) -> str | None:
    return None if value is None else str(value)


def voucher_snapshot(v: dto.Voucher) -> dict:
    """A compact JSON snapshot of a voucher's auditable state."""
    total_debit = quantize_money(sum((ln.debit for ln in v.lines), ZERO))
    return {
        "id": str(v.id),
        "status": v.status,
        "number": v.number,
        "date": v.date.isoformat(),
        "voucher_type_id": str(v.voucher_type_id),
        "total_debit": str(total_debit),
        "cancelled_by_voucher_id": _str(v.cancelled_by_voucher_id),
        "reverses_voucher_id": _str(v.reverses_voucher_id),
        "reversal_voucher_id": _str(v.reversal_voucher_id),
    }


def period_snapshot(p: dto.FinancialPeriod) -> dict:
    """A compact JSON snapshot of a monthly period's auditable state."""
    return {
        "id": str(p.id),
        "fy_id": str(p.fy_id),
        "month": p.month,
        "status": p.status,
        "locked_by": _str(p.locked_by),
        "locked_at": p.locked_at.isoformat() if p.locked_at else None,
    }


def fy_snapshot(fy: dto.FinancialYear) -> dict:
    """A compact JSON snapshot of a financial year's auditable state."""
    return {
        "id": str(fy.id),
        "label": fy.label,
        "status": fy.status,
    }
