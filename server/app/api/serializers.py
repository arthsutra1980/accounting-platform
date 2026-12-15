"""DTO → JSON-dict serializers shared by the API routers."""
from __future__ import annotations

import re
from typing import Callable

from app.domain import document_status, gst_detail, retention
from app.domain import stock as sd
from app.domain import stock_match as sm
from app.domain import party_fields as pf
from app.domain.validate import validate_gstin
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
            "fy_start": c.fy_start.isoformat() if c.fy_start else None,
            "gst_filing_frequency": c.gst_filing_frequency}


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
            "lines": [voucher_line_dict(ln) for ln in v.lines],
            "items": [voucher_item_dict(x) for x in v.items],
            # GST identity (plan 0018 A-C4)
            "party_invoice_no": v.party_invoice_no,
            "party_invoice_date": (v.party_invoice_date.isoformat()
                                   if v.party_invoice_date else None),
            "external_invoice_no": v.external_invoice_no,
            "place_of_supply": v.place_of_supply,
            "party_gstin": v.party_gstin,
            "gst_detail_status": v.gst_detail_status,
            "gst_lines": [gst_detail.line_dict(x) for x in v.gst_lines],
            "invoice_no": gst_detail.invoice_no(
                v.nature, v.party_invoice_no, v.external_invoice_no,
                v.number),
            # credit / debit notes (plan 0018 B-C6)
            "against_voucher_id": _opt(v.against_voucher_id),
            "against_voucher_number": v.against_voucher_number,
            "original_invoice_no": v.original_invoice_no,
            "original_invoice_date": (v.original_invoice_date.isoformat()
                                      if v.original_invoice_date else None),
            "note_reason": v.note_reason,
            "reverse_charge": bool(v.reverse_charge)}


def voucher_item_dict(x: dto.VoucherItemLine) -> dict:
    """Plan 0012 S8: one item line of a voucher."""
    return {"line_no": x.line_no, "stock_item_id": str(x.stock_item_id),
            "name": x.item_name, "qty": sd.fmt_qty(x.qty), "unit": x.unit,
            "rate": sd.fmt_rate(x.rate), "value": sd.fmt_money(x.value),
            "gst_rate": sd.fmt_gst(x.gst_rate),
            "cess_rate": sd.fmt_gst(x.cess_rate),          # plan 0018 E3
            "is_contra": x.is_contra}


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


def ledger_dict(x: dto.Ledger, facts: dict | None = None) -> dict:
    """A ledger; ``facts`` (``group_name`` / ``nature`` / ``kind`` from
    ``app.domain.ledger_kind.ledger_facts``) are merged in when given — the
    plan 0009 contract C1 shape."""
    out = {"id": str(x.id), "account_group_id": str(x.account_group_id),
           "party_id": _opt(x.party_id), "name": x.name, "code": x.code,
           "is_system": x.is_system}
    if facts is not None:
        out.update(facts)
    return out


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


def original_dict(d: dto.Document) -> dict:
    """AC2 (plan 0021): what is known of the stored original. ``stored`` says
    nothing about whether this environment can serve it — the ``/original``
    endpoint decides that."""
    if d.storage_ref:
        state = "stored"
    elif d.original_deleted_at:
        state = "deleted"
    else:
        state = "none"
    known = state != "none"
    return {
        "state": state,
        "content_type": d.content_type if known else None,
        "byte_size": d.byte_size if known else None,
        "retention_class": d.retention_class,
        "retain_until": d.retain_until.isoformat() if d.retain_until else None,
        "deleted_at": (d.original_deleted_at.astimezone(retention.IST)
                       .isoformat() if d.original_deleted_at else None)}


def _document_voucher_dict(v: dto.Voucher) -> dict:
    return {"id": str(v.id), "status": v.status, "number": v.number,
            "source_item_key": v.source_item_key,
            "voucher_type_id": str(v.voucher_type_id),
            "reversal_voucher_id": _opt(v.reversal_voucher_id)}


def _document_base(d: dto.Document, vouchers: list[dto.Voucher],
                   stale: bool) -> dict:
    return {"id": str(d.id), "filename": d.filename, "kind": d.kind,
            "status": d.status, "created_at": _timestamp(d.created_at),
            "confidence": _confidence(reading_invoices(d)),
            # queued / processing and untouched past the stale-job timeout:
            # the user may re-queue it (plan 0008 BE5)
            "stale": stale,
            "vouchers": [_document_voucher_dict(v) for v in vouchers]}


def _shown_invoices(d: dto.Document) -> list[dict]:
    """The invoices the inbox shows: none for a failed document, whose reading
    is a placeholder that holds only the error."""
    if d.status == document_status.FAILED:
        return []
    return reading_invoices(d)


def party_names_to_check(d: dto.Document) -> set[str]:
    """The party names ``document_summary_dict`` needs looked up, so a list
    can ask for a whole page in one query."""
    if d.kind != "invoice":
        return set()
    return {i["party_name"] for i in _shown_invoices(d)
            if isinstance(i.get("party_name"), str) and i["party_name"]}


def _valid_gstin(value) -> str:
    """The invoice's GSTIN normalised, or '' unless it is valid."""
    g = pf.normalise_gstin(str(value or ""))
    return g if g and validate_gstin(g)[0] else ""


def party_gstins_to_check(d: dto.Document) -> set[str]:
    """The (valid, normalised) party GSTINs ``document_summary_dict`` needs
    looked up — the bridge matches by GSTIN first (plan 0011)."""
    if d.kind != "invoice":
        return set()
    return {g for g in (_valid_gstin(i.get("party_gstin"))
                        for i in _shown_invoices(d)) if g}


def _party_is_new(name, kind: str, known_names: set[str],
                  gstin: str = "", known_gstins: frozenset = frozenset()
                  ) -> bool | None:
    """Will bridging this invoice create a party? The bridge matches a valid
    GSTIN first, then the name case-insensitively (and uses a generic ledger
    when there is none); ``known_names`` hold the names that match (the list
    view checks names only). None: the document kind never creates masters
    (GSTR-2A rows)."""
    if kind != "invoice":
        return None
    if gstin and gstin in known_gstins:
        return False
    return bool(name) and name not in known_names


def document_summary_dict(d: dto.Document, vouchers: list[dto.Voucher], *,
                          known_party_names: set[str],
                          known_party_gstins: frozenset = frozenset(),
                          stale: bool = False,
                          has_new_item: bool | None = None) -> dict:
    """One inbox row. A file with several invoices (see ``invoice_count``) shows
    the first one's party and number, and the sum of all the totals.
    ``known_party_names`` must hold whichever of ``party_names_to_check(d)``
    are parties of the company. ``party_is_new`` is true if bridging would
    create a party for any invoice in it (the detail's per-invoice flag), and
    None when there is nothing to bridge (not an invoice document, or no
    reading yet / failed)."""
    invoices = _shown_invoices(d)
    first = invoices[0] if invoices else {}
    totals = [i["invoice_total"] for i in invoices
              if isinstance(i.get("invoice_total"), (int, float))]
    flags = [_party_is_new(i.get("party_name"), d.kind, known_party_names,
                           _valid_gstin(i.get("party_gstin")),
                           known_party_gstins)
             for i in invoices]
    return {**_document_base(d, vouchers, stale),
            "invoice_count": len(invoices),
            "party_name": first.get("party_name") or None,
            "invoice_number": first.get("invoice_number") or None,
            "total": round(sum(totals), 2) if totals else None,
            "party_is_new": (any(flags) if invoices and d.kind == "invoice"
                             else None),
            # plan 0012b T2: any line needs a stock item (None: not an invoice
            # document, no reading, or stock is off)
            "has_new_item": has_new_item}


_INVOICE_FIELDS = ("direction", "party_name", "party_gstin", "invoice_number",
                   "invoice_date", "taxable_total", "invoice_total")
_ITEM_FIELDS = ("description", "hsn_sac", "quantity", "unit", "rate",
                "taxable_value", "gst_rate")
_TAX_FIELDS = ("cgst", "sgst", "igst", "cess", "round_off")


def _gstin_key(value) -> str:
    return pf.normalise_gstin(str(value or ""))


_SPACES = re.compile(r"\s+")


def _name_key(value) -> str:
    """Case- and space-insensitive name comparison key (M11)."""
    return _SPACES.sub("", str(value or "")).casefold()


def _bridge_would_match(name, gstin: str, parties: list[dto.Party]) -> bool:
    """Mirrors the bridge's party lookup: a valid GSTIN, else the name
    (case-insensitive)."""
    if gstin and validate_gstin(gstin)[0] and any(
            _gstin_key(p.gstin) == gstin for p in parties):
        return True
    folded = str(name or "").casefold()
    return any(p.name.casefold() == folded for p in parties)


def _matched_party(index: int, invoice: dict, vouchers: list[dto.Voucher],
                   ledgers: dict, parties: dict) -> dict | None:
    """M11: the party on this invoice's live bridged voucher, and whether its
    name / GSTIN differ from what the invoice prints."""
    live = next((v for v in vouchers if v.source_item_key == index
                 and v.status != "cancelled"), None)
    if live is None:
        return None
    party = None
    for ln in live.lines:
        led = ledgers.get(ln.ledger_id)
        if led is not None and led.party_id in parties:
            party = parties[led.party_id]
            break
    if party is None:
        return None
    printed_gstin = _gstin_key(invoice.get("party_gstin"))
    party_gstin = _gstin_key(party.gstin)
    return {"party_id": str(party.id), "name": party.name,
            "gstin": party.gstin or None,
            "name_differs": (_name_key(invoice.get("party_name"))
                             != _name_key(party.name)),
            "gstin_differs": bool(printed_gstin and party_gstin
                                  and printed_gstin != party_gstin)}


def stock_line_dict(ls: sm.LineStock, *, can_add: bool,
                    can_change: bool) -> dict:
    """Plan 0012b T1: the ``stock`` object of one reading line."""
    mp = ls.mapping
    return {
        "status": ls.status, "via": ls.via, "description_key": ls.key,
        "stock_item_id": _opt(ls.item.id) if ls.item else None,
        "stock_item_name": ls.item.name if ls.item else None,
        "stock_item_unit": ls.item.unit if ls.item else None,
        "mapping_id": _opt(mp.id) if mp else None,
        "mapping_party_id": _opt(mp.party_id) if mp else None,
        "can_add_mapping": ls.status == sm.NEEDS_ITEM and can_add,
        "can_change_mapping": can_change and ls.via != sm.VIA_DISABLED,
        "message": ls.message,
    }


# The company-GSTIN guard's code (ADR-0034), and how many of an invoice's
# printed GSTINs are looked up for the "whose invoice is this?" hint.
_COMPANY_NOT_ON_INVOICE = "COMPANY_NOT_ON_INVOICE"
_HINT_GSTINS = 2


def _matching_company_part(invoice: dict,
                           find_company: Callable[[str], dict | None] | None
                           ) -> dict:
    """Plan 0015 A6: for an invoice the guard flagged, ``matching_company`` is
    the first other company of the org holding a GSTIN printed on it, or None.
    Other invoices get no such field. Looked up when read, never stored."""
    if find_company is None or not any(
            e.get("code") == _COMPANY_NOT_ON_INVOICE
            for e in invoice.get("exceptions") or []):
        return {}
    found = (find_company(g)
             for g in (invoice.get("printed_gstins") or [])[:_HINT_GSTINS])
    return {"matching_company": next((c for c in found if c), None)}


def _invoice_fields_dict(index: int, invoice: dict, kind: str,
                         parties: list[dto.Party],
                         matched_party: dict | None = None,
                         stock: tuple | None = None,
                         find_company=None) -> dict:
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
        "items": [
            {**{f: item.get(f) for f in _ITEM_FIELDS},
             **({} if stock is None else {"stock": stock[2][n]})}
            for n, item in enumerate(i for i in items
                                     if isinstance(i, dict))],
        **({} if stock is None else {"party_id": stock[0],
                                     "has_live_draft": stock[1]}),
        # Is the supplier's GSTIN on a party of this company? None: no GSTIN.
        "party_gstin_known": (
            any(_gstin_key(p.gstin) == gstin for p in parties)
            if booked and gstin else None),
        # Mirrors the bridge: a valid GSTIN first, then the name.
        "party_is_new": (None if not booked else
                         bool(name) and not _bridge_would_match(
                             name, gstin, parties)),
        # plan 0011 M11: the party the live bridged voucher uses
        "matched_party": matched_party,
        **_matching_company_part(invoice, find_company),
    }


def _stock_part(index: int, invoice: dict, kind: str,
                vouchers: list[dto.Voucher], ctx, perms) -> tuple | None:
    """(party_id, has_live_draft, per-line ``stock`` dicts) for one invoice."""
    if ctx is None:
        return None
    from app.services import stock_inbox as inbox
    pid, statuses = inbox.evaluate_invoice(invoice, ctx, kind=kind)
    can_add, can_change = "stock:write" in perms, "masters:write" in perms
    live = any(v.source_item_key == index and v.status == "draft"
               for v in vouchers)
    return (_opt(pid), live, [stock_line_dict(
        ls, can_add=can_add, can_change=can_change) for ls in statuses])


def document_detail_dict(d: dto.Document, vouchers: list[dto.Voucher],
                         parties: list[dto.Party],
                         original: dto.Document | None, *,
                         stale: bool = False,
                         ledgers: list[dto.Ledger] | None = None,
                         stock_ctx=None, perms: frozenset = frozenset(),
                         find_company: Callable[[str], dict | None] | None = None
                         ) -> dict:
    """``original`` is the document a ``rejected_duplicate`` one repeats, if it
    is still in the inbox. ``stock_ctx`` (``services.stock_inbox.StockCtx``)
    adds each line's stock status (plan 0012b T1). ``find_company`` maps a GSTIN
    to the ``{id, name}`` of another company of the org (plan 0015 A6)."""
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
    ledger_map = {x.id: x for x in ledgers or []}
    party_map = {p.id: p for p in parties}
    return {
        **_document_base(d, vouchers, stale),
        "extraction": d.extraction_json,
        "discarded_at": _timestamp(d.discarded_at),
        "original": original_dict(d),
        "invoices": [_invoice_fields_dict(
            n, i, d.kind, parties,
            _matched_party(n, i, vouchers, ledger_map, party_map),
            _stock_part(n, i, d.kind, vouchers, stock_ctx, perms),
            find_company)
            for n, i in enumerate(_shown_invoices(d))],
        "stock_masters": "deferred",
        "duplicate": duplicate,
    }


# --- reports (plan 0014, contract R1-R3). Money is already 2 dp -----------------
def _opt_str(value):
    return None if value is None else str(value)


def day_book_dict(book) -> dict:
    """R1; ``book`` is app.services.reports.DayBook."""
    return {
        "fy_id": str(book.fy_id), "from": book.date_from.isoformat(),
        "to": book.date_to.isoformat(), "q": book.q,
        "include_cancelled": book.include_cancelled, "page": book.page,
        "page_size": book.page_size, "count": book.count,
        "total": str(book.total),
        "vouchers": [{
            "id": str(v.id), "number": v.number, "date": v.date.isoformat(),
            "type_code": v.type_code, "type_name": v.type_name,
            "status": v.status, "role": v.role, "party": v.party,
            "parties": v.parties, "narration": v.narration,
            "amount": str(v.amount), "reversed_by": _opt_str(v.reversed_by),
            "reverses": _opt_str(v.reverses),
            "cancelled_by": _opt_str(v.cancelled_by),
            "invoice_no": v.invoice_no,
            "party_gstin": v.party_gstin} for v in book.vouchers]}


def _not_counted(rows) -> list:
    return [{"stock_item_id": str(x.stock_item_id), "name": x.name,
             "close_qty": sd.fmt_qty(x.close_qty)} for x in rows]


def _pnl_section(section) -> dict:
    return {"total": str(section.total), "ledgers": [
        {"ledger_id": str(x.ledger_id), "name": x.name, "code": x.code,
         "amount": str(x.amount)} for x in section.ledgers]}


def profit_and_loss_dict(report) -> dict:
    """R2; ``report`` is app.services.reports.ProfitAndLossReport."""
    p = report.statement
    return {
        "fy_id": str(report.fy_id), "from": report.date_from.isoformat(),
        "to": report.date_to.isoformat(),
        "revenue": _pnl_section(p.revenue),
        "direct_incomes": _pnl_section(p.direct_incomes),
        "opening_stock": str(p.opening_stock),
        "purchases": _pnl_section(p.purchases),
        "direct_expenses": _pnl_section(p.direct_expenses),
        "closing_stock": str(p.closing_stock), "cogs": str(p.cogs),
        "gross_profit": str(p.gross_profit),
        "other_incomes": _pnl_section(p.other_incomes),
        "indirect_expenses": _pnl_section(p.indirect_expenses),
        "net_profit": str(p.net_profit),
        "gross_margin_pct": _opt_str(p.gross_margin_pct),
        "net_margin_pct": _opt_str(p.net_margin_pct),
        "stock_tracking": report.stock_tracking,
        "stock_not_counted": _not_counted(report.stock_not_counted)}


def _sheet_group(g) -> dict:
    return {
        "group_id": str(g.group_id), "name": g.name, "moved": g.moved,
        "amount": str(g.amount), "party_total": str(g.party_total),
        "ledgers": [{
            "ledger_id": str(x.ledger_id), "name": x.name, "code": x.code,
            "amount": str(x.amount), "is_party": x.is_party,
            "source": x.source} for x in g.ledgers],
        "children": [_sheet_group(c) for c in g.children]}


def _sheet_side(side) -> dict:
    return {"total": str(side.total),
            "groups": [_sheet_group(g) for g in side.groups]}


def balance_sheet_dict(report) -> dict:
    """R3; ``report`` is app.services.reports.BalanceSheetReport."""
    b = report.sheet
    return {
        "fy_id": str(report.fy_id), "as_of": report.as_of.isoformat(),
        "assets": _sheet_side(b.assets),
        "liabilities": _sheet_side(b.liabilities),
        "equity": _sheet_side(b.equity),
        "current_profit": str(b.current_profit),
        "closing_stock": str(b.closing_stock),
        "equity_and_liabilities_total": str(b.equity_and_liabilities_total),
        "balanced": b.balanced, "difference": str(b.difference),
        "opening_difference": str(b.opening_difference),
        "stock_tracking": report.stock_tracking,
        "stock_not_counted": _not_counted(report.stock_not_counted)}
