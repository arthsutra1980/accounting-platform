"""The GST page's reads: periods, GSTR-1, GSTR-3B, the tax registers, the
exceptions list and their Excel files (plan 0018 C3, contract C-C2…C-C8).

Loads the period's Sales / Purchase / Credit Note / Debit Note vouchers through
the repository ports, turns them into ``gst_returns.GstVoucher`` rows and calls
the pure ``app.domain.gst_returns`` rules (ADR-0033 pattern). Reads only:
nothing here writes. ORM-free (P3); runs in the request's RLS-scoped
transaction, so another company's vouchers are never seen.

Statements per request do not grow with the number of vouchers: the period's
vouchers (plus their lines, GST lines and item lines, batched), the vouchers
that reversed them and the invoices notes are against (one each), the
company's ledgers and parties, the stock items on the vouchers.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional

from app.domain import gst_excel
from app.domain import gst_returns as gr
from app.domain.money import ZERO
from app.ports import dto
from app.ports.company_repo import CompanyRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.party_repo import PartyRepo
from app.ports.stock_repo import StockRepo
from app.ports.voucher_repo import VoucherRepo


class GstQueryError(ValueError):
    """A bad period key or filter (→ 422; the message is user-facing)."""


@dataclass(frozen=True)
class GstPorts:
    voucher_repo: VoucherRepo
    ledger_repo: LedgerRepo
    party_repo: PartyRepo
    company_repo: CompanyRepo
    stock_repo: Optional[StockRepo] = None


@dataclass(frozen=True)
class Loaded:
    company: dto.Company
    period: gr.Period
    selection: gr.Selection


# --- inputs ----------------------------------------------------------------------
def parse_period(key: Optional[str]) -> gr.Period:
    try:
        return gr.parse_period(key)
    except gr.PeriodError as exc:
        raise GstQueryError(str(exc)) from exc


def parse_party_ledger_id(raw: Optional[str]) -> Optional[uuid.UUID]:
    if raw is None or not raw.strip():
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError as exc:
        raise GstQueryError("party_ledger_id must be a ledger id") from exc


def parse_gst_rate(raw: Optional[str]) -> Optional[Decimal]:
    if raw is None or not raw.strip():
        return None
    try:
        rate = Decimal(raw.strip())
    except InvalidOperation as exc:
        raise GstQueryError("gst_rate must be a number like 18") from exc
    if not rate.is_finite() or rate < 0 or rate > 100:
        raise GstQueryError("gst_rate must be a number from 0 to 100")
    return rate


# --- periods (C-C2) -------------------------------------------------------------
def periods(company: dto.Company, fy: dto.FinancialYear) -> dict:
    frequency = company.gst_filing_frequency or gr.MONTHLY
    rows = gr.periods_for_fy(start=fy.start_date, end=fy.end_date,
                             label=fy.label, frequency=frequency)
    return {"frequency": frequency, "periods": [p.as_dict() for p in rows]}


# --- loading -------------------------------------------------------------------------
def _party_line(v: dto.Voucher, ledgers: Dict[uuid.UUID, dto.Ledger]):
    for ln in v.lines:
        led = ledgers.get(ln.ledger_id)
        if led is not None and led.party_id is not None:
            return led, ln
    return None, None


def _lines(v: dto.Voucher) -> tuple:
    return tuple(gr.Line(gst_rate=x.gst_rate, taxable=x.taxable_value,
                         igst=x.igst, cgst=x.cgst, sgst=x.sgst,
                         cess=x.cess or ZERO, hsn=x.hsn_sac, qty=x.qty,
                         uqc=x.uqc)
                 for x in v.gst_lines)


def _value(v: dto.Voucher, ledgers) -> Optional[Decimal]:
    _, ln = _party_line(v, ledgers)
    if ln is None:
        return None
    return ln.debit if ln.debit else ln.credit


def load(ports: GstPorts, company_id: uuid.UUID,
         period: gr.Period) -> Loaded:
    company = ports.company_repo.get(company_id)
    if company is None:
        raise LookupError("Company not found")
    raw = ports.voucher_repo.list_gst_period(
        company_id, date_from=period.start, date_to=period.end,
        natures=gr.GST_NATURES)
    ledgers = {x.id: x for x in ports.ledger_repo.list_for_company(company_id)}
    parties = {x.id: x for x in ports.party_repo.list_for_company(company_id)}

    contra_ids = {v.cancelled_by_voucher_id for v in raw
                  if v.cancelled_by_voucher_id is not None}
    reversal_ids = {v.reversal_voucher_id for v in raw
                    if v.reversal_voucher_id is not None}
    original_ids = {v.against_voucher_id for v in raw
                    if v.against_voucher_id is not None}
    others = ports.voucher_repo.get_many(reversal_ids | original_ids)

    item_ids = {x.stock_item_id for v in raw for x in v.items
                if not x.is_contra}
    items = (ports.stock_repo.get_items(item_ids)
             if item_ids and ports.stock_repo is not None else {})

    rows: List[gr.GstVoucher] = []
    for v in raw:
        led, _ = _party_line(v, ledgers)
        party = parties.get(led.party_id) if led is not None else None
        reversal = others.get(v.reversal_voucher_id) \
            if v.reversal_voucher_id else None
        original = None
        o = others.get(v.against_voucher_id) if v.against_voucher_id else None
        if o is not None:
            o_lines = _lines(o)
            original = gr.Original(
                id=o.id, party_gstin=o.party_gstin,
                place_of_supply=o.place_of_supply,
                invoice_value=(_value(o, ledgers)
                               if _value(o, ledgers) is not None else
                               sum((x.taxable + x.igst + x.cgst + x.sgst
                                    + x.cess for x in o_lines), ZERO)),
                has_igst=any(x.igst for x in o_lines))
        names: Dict[tuple, set] = {}
        for x in v.items:
            if x.is_contra:
                continue
            item = items.get(x.stock_item_id)
            hsn = ((item.hsn_sac if item else None) or "").strip() or None
            rate = x.gst_rate if x.gst_rate is not None else (
                item.gst_rate if item else None)
            if rate is None:
                continue
            name = (item.name if item else None) or x.item_name or ""
            names.setdefault((hsn, Decimal(rate).normalize()), set()).add(name)
        rows.append(gr.GstVoucher(
            id=v.id, nature=v.nature, number=v.number, date=v.date,
            status=v.status, voucher_type_id=v.voucher_type_id,
            is_correction=(v.id in contra_ids
                           or v.reverses_voucher_id is not None),
            reversal_date=reversal.date if reversal is not None else None,
            party_ledger_id=led.id if led is not None else None,
            party_name=(party.name if party is not None
                        else (led.name if led is not None else None)),
            party_registration_type=(party.registration_type
                                     if party is not None else None),
            party_state_code=party.state_code if party is not None else None,
            party_gstin=v.party_gstin or None,
            place_of_supply=v.place_of_supply,
            gst_detail_status=v.gst_detail_status,
            party_invoice_no=v.party_invoice_no,
            party_invoice_date=v.party_invoice_date,
            external_invoice_no=v.external_invoice_no,
            original_invoice_no=v.original_invoice_no,
            original_invoice_date=v.original_invoice_date,
            original=original, invoice_value=_value(v, ledgers),
            lines=_lines(v),
            item_names={k: tuple(sorted(s)) for k, s in names.items()},
            reverse_charge=bool(v.reverse_charge),
            party_reverse_charge_default=bool(
                party.reverse_charge_default) if party is not None
            else False))
    return Loaded(company=company, period=period,
                  selection=gr.select(rows, period))


# --- reads ----------------------------------------------------------------------
def gstr1(loaded: Loaded) -> dict:
    out = gr.gstr1(loaded.selection, company_state=loaded.company.state_code)
    return {"period": loaded.period.key,
            "company_gstin": loaded.company.gstin or "",
            "sections": out["sections"], "totals": out["totals"]}


def gstr3b(loaded: Loaded, *, itc: Optional[dict] = None,
           itc_run_id: Optional[uuid.UUID] = None) -> dict:
    """C-C5; with ``itc`` (D-C7) 4A(5) is the reconciliation's eligible ITC
    and the response names the run used (``itc_run_id``)."""
    out = {"period": loaded.period.key,
           **gr.gstr3b(loaded.selection,
                       company_state=loaded.company.state_code, itc=itc)}
    if itc is not None:
        out["itc_run_id"] = itc_run_id
    return out


def register(loaded: Loaded, kind: str, *,
             party_ledger_id: Optional[uuid.UUID] = None,
             gst_rate: Optional[Decimal] = None) -> dict:
    return {"period": loaded.period.key, "kind": kind,
            **gr.register(loaded.selection, kind,
                          party_ledger_id=party_ledger_id, gst_rate=gst_rate)}


def exceptions(loaded: Loaded) -> List[dict]:
    return gr.exceptions_list(loaded.selection)


# --- Excel (C-C8) ------------------------------------------------------------------
def _gstin_part(company: dto.Company) -> str:
    return company.gstin or "NOGSTIN"


def gstr1_xlsx(loaded: Loaded):
    data = gst_excel.gstr1_workbook(gstr1(loaded)["sections"])
    return data, (f"GSTR1_{_gstin_part(loaded.company)}_"
                  f"{loaded.period.key}.xlsx")


def gstr3b_xlsx(loaded: Loaded, data: Optional[dict] = None):
    data = gst_excel.gstr3b_workbook(
        data if data is not None else gstr3b(loaded),
        period_label=loaded.period.label,
        company_gstin=loaded.company.gstin)
    return data, (f"GSTR3B_{_gstin_part(loaded.company)}_"
                  f"{loaded.period.key}.xlsx")


def register_xlsx(loaded: Loaded, kind: str, **filters):
    data = gst_excel.register_workbook(register(loaded, kind, **filters),
                                       kind=kind)
    label = "Output" if kind == "output" else "Input"
    return data, (f"GST_{label}_Register_{_gstin_part(loaded.company)}_"
                  f"{loaded.period.key}.xlsx")
