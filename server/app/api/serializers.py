"""DTO → JSON-dict serializers shared by the API routers."""
from __future__ import annotations

from app.ports import dto


def user_dict(u: dto.User) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name, "status": u.status}


def org_dict(o: dto.Org) -> dict:
    return {"id": str(o.id), "name": o.name, "org_type": o.org_type,
            "pan": o.pan, "address": o.address}


def company_dict(c: dto.Company) -> dict:
    return {"id": str(c.id), "org_id": str(c.org_id), "name": c.name,
            "gstin": c.gstin, "state_code": c.state_code, "pan": c.pan,
            "registration_type": c.registration_type, "address": c.address,
            "pincode": c.pincode, "stock_enabled": c.stock_enabled,
            "fy_start": c.fy_start.isoformat() if c.fy_start else None}


def membership_dict(m: dto.Membership) -> dict:
    return {"id": str(m.id), "user_id": str(m.user_id), "org_id": str(m.org_id),
            "company_id": None if m.company_id is None else str(m.company_id),
            "role": m.role, "status": m.status}


def invitation_dict(i: dto.Invitation) -> dict:
    """Invitation without the token (never returned)."""
    return {"id": str(i.id), "org_id": str(i.org_id), "email": i.email,
            "grants": i.grants, "status": i.status,
            "expires_at": i.expires_at.isoformat(),
            "invited_by": None if i.invited_by is None else str(i.invited_by)}


# --- accounting engine (Module 6, Phase C4.4) -------------------------------
def _opt(value) -> str | None:
    return None if value is None else str(value)


def voucher_line_dict(ln: dto.VoucherLine) -> dict:
    return {"id": str(ln.id), "ledger_id": str(ln.ledger_id),
            "line_no": ln.line_no, "debit": str(ln.debit),
            "credit": str(ln.credit), "narration": ln.narration,
            "bill_ref": ln.bill_ref, "bill_type": ln.bill_type,
            "cost_centre_id": _opt(ln.cost_centre_id)}


def voucher_dict(v: dto.Voucher) -> dict:
    return {"id": str(v.id), "fy_id": str(v.fy_id),
            "voucher_type_id": str(v.voucher_type_id), "number": v.number,
            "date": v.date.isoformat(), "status": v.status,
            "narration": v.narration, "source": v.source,
            "source_document_id": _opt(v.source_document_id),
        "source_item_key": v.source_item_key,
            "cancelled_by_voucher_id": _opt(v.cancelled_by_voucher_id),
            "reverses_voucher_id": _opt(v.reverses_voucher_id),
            "reversal_voucher_id": _opt(v.reversal_voucher_id),
            "posted_by": _opt(v.posted_by),
            "posted_at": v.posted_at.isoformat() if v.posted_at else None,
            "lines": [voucher_line_dict(ln) for ln in v.lines]}


def ledger_entry_dict(e: dto.LedgerEntry) -> dict:
    return {"id": str(e.id), "voucher_id": str(e.voucher_id),
            "ledger_id": str(e.ledger_id), "line_no": e.line_no,
            "entry_date": e.entry_date.isoformat(), "debit": str(e.debit),
            "credit": str(e.credit), "narration": e.narration,
            "bill_ref": e.bill_ref, "bill_type": e.bill_type,
            "cost_centre_id": _opt(e.cost_centre_id),
            "period_id": _opt(e.period_id)}


def financial_year_dict(f: dto.FinancialYear) -> dict:
    return {"id": str(f.id), "start_date": f.start_date.isoformat(),
            "end_date": f.end_date.isoformat(), "label": f.label,
            "status": f.status}


def financial_period_dict(p: dto.FinancialPeriod) -> dict:
    return {"id": str(p.id), "fy_id": str(p.fy_id), "month": p.month,
            "status": p.status, "locked_by": _opt(p.locked_by),
            "locked_at": p.locked_at.isoformat() if p.locked_at else None}


def trial_balance_dict(report) -> dict:
    """``report`` is app.services.trial_balance.TrialBalanceReport."""
    return {
        "fy_id": str(report.fy_id),
        "as_of": report.as_of.isoformat() if report.as_of else None,
        "balanced": report.balanced,
        "total_debit": str(report.total_debit),
        "total_credit": str(report.total_credit),
        "lines": [
            {"ledger_id": str(ln.ledger_id), "code": ln.code, "name": ln.name,
             "nature": ln.nature, "debit": str(ln.debit),
             "credit": str(ln.credit)}
            for ln in report.lines],
    }


def ledger_dict(x: dto.Ledger) -> dict:
    return {"id": str(x.id), "account_group_id": str(x.account_group_id),
            "party_id": _opt(x.party_id), "name": x.name, "code": x.code,
            "is_system": x.is_system}


def voucher_type_dict(v: dto.VoucherType) -> dict:
    return {"id": str(v.id), "name": v.name, "code": v.code,
            "nature": v.nature, "number_prefix": v.number_prefix,
            "number_width": v.number_width, "is_system": v.is_system}


def ledger_view_dict(view) -> dict:
    """``view`` is app.services.trial_balance.LedgerBalanceView."""
    return {
        "ledger_id": str(view.ledger_id), "code": view.code, "name": view.name,
        "nature": view.nature, "total_debit": str(view.total_debit),
        "total_credit": str(view.total_credit), "net": str(view.net),
        "entries": [ledger_entry_dict(e) for e in view.entries],
    }
