"""DTO → JSON-dict serializers shared by the API routers."""
from __future__ import annotations

from app.domain import document_status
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


# --- document inbox (plan 0008, BE3) ----------------------------------------
def reading_invoices(d: dto.Document) -> list[dict]:
    """The invoices in the stored reading (the reviewed one once a review has
    been saved, since that replaces the extracted one)."""
    reading = d.extraction_json
    stored = reading.get("invoices") if isinstance(reading, dict) else None
    if not isinstance(stored, list):
        return []
    return [i for i in stored if isinstance(i, dict)]


def _confidence(invoices: list[dict]) -> float | None:
    """The lowest OCR confidence the reading reports, or None if it reports
    none."""
    found = [i["confidence"] for i in invoices
             if isinstance(i.get("confidence"), (int, float))]
    return min(found, default=None)


def _timestamp(value) -> str | None:
    return value.isoformat() if value else None


def _document_voucher_dict(v: dto.Voucher) -> dict:
    return {"id": str(v.id), "status": v.status, "number": v.number,
            "source_item_key": v.source_item_key,
            "voucher_type_id": str(v.voucher_type_id),
            "reversal_voucher_id": _opt(v.reversal_voucher_id)}


def _document_base(d: dto.Document, vouchers: list[dto.Voucher]) -> dict:
    return {"id": str(d.id), "filename": d.filename, "kind": d.kind,
            "status": d.status, "created_at": _timestamp(d.created_at),
            "confidence": _confidence(reading_invoices(d)),
            "vouchers": [_document_voucher_dict(v) for v in vouchers]}


def document_summary_dict(d: dto.Document,
                          vouchers: list[dto.Voucher]) -> dict:
    """One inbox row. A file with several invoices (see ``invoice_count``) shows
    the first one's party and number, and the sum of all the totals."""
    invoices = reading_invoices(d)
    first = invoices[0] if invoices else {}
    totals = [i["invoice_total"] for i in invoices
              if isinstance(i.get("invoice_total"), (int, float))]
    # a failed document's reading is a placeholder that holds only the error
    readable = d.status != document_status.FAILED
    return {**_document_base(d, vouchers),
            "invoice_count": len(invoices) if readable else 0,
            "party_name": first.get("party_name") or None,
            "invoice_number": first.get("invoice_number") or None,
            "total": round(sum(totals), 2) if totals and readable else None}


_INVOICE_FIELDS = ("direction", "party_name", "party_gstin", "invoice_number",
                   "invoice_date", "taxable_total", "invoice_total")
_ITEM_FIELDS = ("description", "hsn_sac", "quantity", "unit", "rate",
                "taxable_value", "gst_rate")
_TAX_FIELDS = ("cgst", "sgst", "igst", "cess", "round_off")


def _gstin_key(value) -> str:
    return str(value or "").strip().upper()


def _invoice_fields_dict(index: int, invoice: dict, kind: str,
                         parties: list[dto.Party]) -> dict:
    tax = invoice.get("tax")
    tax = tax if isinstance(tax, dict) else {}
    items = invoice.get("items")
    items = items if isinstance(items, list) else []
    name = invoice.get("party_name")
    gstin = _gstin_key(invoice.get("party_gstin"))
    booked = kind == "invoice"           # GSTR-2A rows never create masters
    return {
        "invoice_index": index,
        **{f: invoice.get(f) for f in _INVOICE_FIELDS},
        **{f: tax.get(f) for f in _TAX_FIELDS},
        "items": [{f: item.get(f) for f in _ITEM_FIELDS}
                  for item in items if isinstance(item, dict)],
        # Is the supplier's GSTIN on a party of this company? None: no GSTIN.
        "party_gstin_known": (
            any(_gstin_key(p.gstin) == gstin for p in parties)
            if booked and gstin else None),
        # Will bridging create a party? The bridge matches by exact name (and
        # uses a generic ledger when there is none), so this can differ from
        # ``party_gstin_known``.
        "party_is_new": (
            bool(name) and all(p.name != name for p in parties)
            if booked else None),
    }


def document_detail_dict(d: dto.Document, vouchers: list[dto.Voucher],
                         parties: list[dto.Party],
                         original: dto.Document | None) -> dict:
    """``original`` is the document a ``rejected_duplicate`` one repeats, if it
    is still in the inbox."""
    duplicate = None
    if d.status == document_status.REJECTED_DUPLICATE:
        reason = next(
            (e.get("message") for i in reading_invoices(d)
             for e in i.get("exceptions") or []
             if e.get("code") == "DUPLICATE_DOCUMENT"), None)
        duplicate = {
            "reason": reason,
            "original_document_id":
                None if original is None else str(original.id),
            "original_filename":
                None if original is None else original.filename}
    return {
        **_document_base(d, vouchers),
        "extraction": d.extraction_json,
        "discarded_at": _timestamp(d.discarded_at),
        "invoices": [] if d.status == document_status.FAILED else [
            _invoice_fields_dict(n, i, d.kind, parties)
            for n, i in enumerate(reading_invoices(d))],
        # no stock masters yet: item lines are shown from the reading only
        "stock_masters": "deferred",
        "duplicate": duplicate,
    }
