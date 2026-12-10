"""GST identity + detail of sales/purchase vouchers: the post-time refusals and
derivation, and draft edits of the invoice fields (plan 0018 A3, ADR-0039).

The rules are the pure ``app.domain.gst_detail``; this module loads the rows
they need through the repository ports. ORM-free (P3).

At **post** (``prepare_post``, called by the posting engine BEFORE it claims the
voucher): a purchase from a Regular supplier must carry the supplier's invoice
no. and date, and a posted purchase with the same (supplier GSTIN, normalised
invoice no., FY) refuses the post (409). It also returns what to store: the
counter-party GSTIN snapshot, the place of supply and — for a raw-line draft
that has no GST lines — the lines derived from its ledger lines (and item
lines), with ``gst_detail_status``. ``incomplete`` never blocks posting.
"""
from __future__ import annotations

import dataclasses
import re
import uuid
from dataclasses import dataclass
from datetime import date as date_t
from decimal import Decimal
from typing import List, Optional

from app.domain import config
from app.domain import gst_detail as gd
from app.domain.money import ZERO, quantize_money
from app.domain.validate import validate_gstin
from app.domain import manual_entry
from app.domain import party_fields
from app.ports import dto
from app.ports.company_repo import CompanyRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.party_repo import PartyRepo
from app.ports.stock_repo import StockRepo
from app.ports.voucher_repo import GstDetailInput, VoucherRepo

NEEDS_SUPPLIER_INVOICE = "Enter the supplier's invoice no. and date before posting"
_GST_NATURES = (gd.KIND_SALES, gd.KIND_PURCHASE, gd.KIND_CREDIT_NOTE,
                gd.KIND_DEBIT_NOTE)


class GstDetailRefused(ValueError):
    """Posting refused on the GST identity (→ 409, the message is user-facing)."""


class GstIdentityError(ValueError):
    """A draft edit of an invoice field is invalid (→ 422)."""


@dataclass(frozen=True)
class GstPorts:
    voucher_repo: VoucherRepo
    ledger_repo: LedgerRepo
    party_repo: PartyRepo
    company_repo: CompanyRepo
    stock_repo: Optional[StockRepo] = None


def is_gst_nature(nature: Optional[str]) -> bool:
    return nature in _GST_NATURES


def party_of(voucher: dto.Voucher, ports: GstPorts) -> Optional[dto.Party]:
    """The counter-party of an invoice: the party behind its party ledger."""
    for ln in voucher.lines:
        led = ports.ledger_repo.get(ln.ledger_id)
        if led is not None and led.party_id is not None:
            return ports.party_repo.get(led.party_id)
    return None


def registered(party: Optional[dto.Party]) -> bool:
    return bool(party and party.gstin and party.registration_type == "Regular")


def derive(voucher: dto.Voucher, ports: GstPorts) -> gd.Derivation:
    """The GST lines of ``voucher`` re-derived from its ledger + item lines."""
    kind = voucher.nature
    rows = []
    for ln in voucher.lines:
        led = ports.ledger_repo.get(ln.ledger_id)
        if led is not None:
            rows.append((led.name, led.code, ln.debit, ln.credit))
    taxable, cgst, sgst, igst = gd.tally_ledger_lines(kind, rows)
    originals = [x for x in voucher.items if not x.is_contra]
    hsn = {}
    if originals and ports.stock_repo is not None:
        found = ports.stock_repo.get_items({x.stock_item_id for x in originals})
        hsn = {k: v.hsn_sac for k, v in found.items()}
    items = [gd.DerivedItem(hsn_sac=hsn.get(x.stock_item_id), unit=x.unit,
                            qty=x.qty, gst_rate=x.gst_rate, value=x.value)
             for x in originals]
    return gd.derive_gst_lines(taxable_by_rate=taxable, cgst=cgst, sgst=sgst,
                               igst=igst, items=items,
                               cess=gd.tally_cess(kind, rows))


def _invoice_fields_ok(v: dto.Voucher) -> bool:
    return bool(v.party_invoice_no and v.party_invoice_date)


def check_post(voucher: dto.Voucher, ports: GstPorts,
               party: Optional[dto.Party]) -> None:
    """The A-C3 refusals for a purchase (raises ``GstDetailRefused``)."""
    if voucher.nature != gd.KIND_PURCHASE:
        return
    if registered(party) and not _invoice_fields_ok(voucher):
        raise GstDetailRefused(NEEDS_SUPPLIER_INVOICE)
    gstin = party_fields.normalise_gstin(party.gstin) if party else ""
    if gstin and voucher.party_invoice_no:
        norm = gd.normalise_invoice_no(voucher.party_invoice_no)
        if norm:
            other = ports.voucher_repo.find_posted_purchase_by_invoice(
                company_id=voucher.company_id, fy_id=voucher.fy_id,
                party_gstin=gstin, invoice_no_normalised=norm,
                exclude_id=voucher.id)
            if other is not None:
                raise GstDetailRefused(
                    f"Supplier invoice {voucher.party_invoice_no} from "
                    f"{gstin} is already posted as {other.number}")


def duplicate_of(*, company_id: uuid.UUID, fy_id: uuid.UUID, gstin: str,
                 invoice_no: Optional[str], ports: GstPorts,
                 exclude_id: Optional[uuid.UUID] = None
                 ) -> Optional[dto.Voucher]:
    """A posted purchase already carrying this supplier invoice (draft warning)."""
    gstin = party_fields.normalise_gstin(gstin)
    norm = gd.normalise_invoice_no(invoice_no)
    if not gstin or not norm:
        return None
    return ports.voucher_repo.find_posted_purchase_by_invoice(
        company_id=company_id, fy_id=fy_id, party_gstin=gstin,
        invoice_no_normalised=norm, exclude_id=exclude_id)


def _snapshot(voucher: dto.Voucher, ports: GstPorts,
              party: Optional[dto.Party], lines_ok: bool) -> GstDetailInput:
    company = ports.company_repo.get(voucher.company_id)
    pos = voucher.place_of_supply or gd.place_of_supply(
        voucher.nature, (company.state_code if company else "") or "",
        party.state_code if party else "")
    gstin = party_fields.normalise_gstin(party.gstin) if party else ""
    status = gd.detail_status(
        kind=voucher.nature, has_lines=lines_ok, place=pos,
        party_registered=registered(party),
        invoice_no=voucher.party_invoice_no,
        invoice_date=voucher.party_invoice_date)
    return GstDetailInput(
        party_invoice_no=voucher.party_invoice_no,
        party_invoice_date=voucher.party_invoice_date,
        external_invoice_no=voucher.external_invoice_no,
        place_of_supply=pos, party_gstin=gstin or voucher.party_gstin or None,
        gst_detail_status=status)


@dataclass(frozen=True)
class PostPlan:
    """What the posting engine writes once it has claimed the voucher."""
    gst: GstDetailInput
    replace_lines: bool


def prepare_post(voucher: dto.Voucher, ports: GstPorts) -> Optional[PostPlan]:
    """Refuse or plan the GST side of a post; None for non-GST voucher types.
    (The contra vouchers of cancel/reverse post through ``corrections`` without
    GST ports, so they never get here.)"""
    if not is_gst_nature(voucher.nature):
        return None
    party = party_of(voucher, ports)
    check_post(voucher, ports, party)
    if voucher.gst_lines:
        return PostPlan(_snapshot(voucher, ports, party, True), False)
    derived = derive(voucher, ports)
    snap = _snapshot(voucher, ports, party, derived.complete)
    return PostPlan(dataclasses.replace(snap, lines=derived.lines),
                    derived.complete)


# --- draft edits (PUT /vouchers/{id}) ------------------------------------------
def edit_identity(voucher: dto.Voucher, provided: dict, *,
                  effective_date: date_t, ports: GstPorts) -> dto.Voucher:
    """Apply the invoice fields of a draft edit (``provided`` holds only the
    fields the client sent; ``""`` clears) and refresh ``gst_detail_status``.
    Fields of the other direction are ignored (A-C1)."""
    nature = voucher.nature
    if not is_gst_nature(nature):
        return voucher
    try:
        new = manual_entry.parse_identity(provided, nature, effective_date)
    except manual_entry.EntryError as exc:
        raise GstIdentityError(str(exc)) from exc
    fields = {k: new[k] for k in new if k in provided}
    inv_date = fields.get("party_invoice_date", voucher.party_invoice_date)
    if inv_date is not None and inv_date > effective_date:
        raise GstIdentityError("party_invoice_date cannot be after the entry date")
    merged = dataclasses.replace(voucher, **fields)
    snap = _snapshot(merged, ports, party_of(voucher, ports),
                     bool(voucher.gst_lines))
    return ports.voucher_repo.set_gst_detail(voucher.id, snap)


def clear_stale_lines(voucher: dto.Voucher, ports: GstPorts) -> dto.Voucher:
    """A draft's ledger lines were replaced: its GST lines no longer describe it,
    so drop them (they are derived afresh at post)."""
    if not voucher.gst_lines:
        return voucher
    snap = GstDetailInput(
        party_invoice_no=voucher.party_invoice_no,
        party_invoice_date=voucher.party_invoice_date,
        external_invoice_no=voucher.external_invoice_no,
        place_of_supply=voucher.place_of_supply,
        party_gstin=voucher.party_gstin,
        gst_detail_status=gd.STATUS_INCOMPLETE, lines=[])
    return ports.voucher_repo.set_gst_detail(voucher.id, snap,
                                             replace_lines=True)


# --- OCR bridge (plan 0018 A4) ---------------------------------------------------
_HSN_RE = re.compile(r"\D")


def _clean_hsn(raw: Optional[str]) -> Optional[str]:
    digits = _HSN_RE.sub("", raw or "")
    return digits if 4 <= len(digits) <= 8 else None


def _dec(value) -> Optional[Decimal]:
    if value is None:
        return None
    return Decimal(str(value))


def from_extraction(invoice, kind: str, voucher_date: date_t,
                    company_state: str, ledger_rows) -> GstDetailInput:
    """The GST identity + lines of an invoice read by OCR (``kind`` is
    ``sales`` / ``purchase``). The reader only supplies printed fields; the
    breakdown is derived here (P4): line items give the per-(rate, HSN) split
    and the journal's tax heads — which the voucher posts — are authoritative,
    so the lines are kept only if they add up to them exactly. Otherwise it
    falls back to one line per nominal rate, else no lines (``incomplete``)."""
    gstin = party_fields.normalise_gstin(invoice.party_gstin)
    if not (gstin and validate_gstin(gstin)[0]):
        gstin = ""
    number = (invoice.invoice_number or "").strip()
    number = number if (number and len(number) <= gd.INVOICE_NO_MAX
                        and number.isprintable()) else None
    inv_date = None
    try:
        inv_date = date_t.fromisoformat((invoice.invoice_date or "")[:10])
    except ValueError:
        pass
    if inv_date is not None and inv_date > voucher_date:
        inv_date = None
    printed = (invoice.place_of_supply_code or "").strip()
    pos = (printed if printed in config.STATE_CODES else gd.place_of_supply(
        kind, company_state, invoice.party_state_code or ""))

    taxable, cgst, sgst, igst = gd.tally_ledger_lines(kind, ledger_rows)
    derived = gd.Derivation([], False)
    items = []
    by_rate = {}
    default_rate = next(iter(taxable)) if len(taxable) == 1 else None
    for li in invoice.items:
        value = _dec(li.taxable_value if li.taxable_value is not None
                     else li.amount)
        rate = _dec(li.gst_rate) if li.gst_rate is not None else default_rate
        if value is None or rate is None:
            items = []
            break
        value = quantize_money(value)
        qty = _dec(li.quantity)
        items.append(gd.DerivedItem(
            hsn_sac=_clean_hsn(li.hsn_sac), unit=li.unit or None,
            qty=None if qty is None else qty.quantize(Decimal("0.001")),
            gst_rate=rate, value=value))
        by_rate[rate] = by_rate.get(rate, ZERO) + value
    if items and sum(by_rate.values(), ZERO) == sum(taxable.values(), ZERO):
        derived = gd.derive_gst_lines(taxable_by_rate=by_rate, cgst=cgst,
                                      sgst=sgst, igst=igst, items=items)
    if not derived.complete:
        derived = gd.derive_gst_lines(taxable_by_rate=taxable, cgst=cgst,
                                      sgst=sgst, igst=igst)
    registered_party = bool(gstin) and (
        (invoice.party_registration_type or "Regular") == "Regular")
    is_purchase = kind == gd.KIND_PURCHASE
    no = number if is_purchase else None
    status = gd.detail_status(
        kind=kind, has_lines=derived.complete, place=pos,
        party_registered=registered_party, invoice_no=no,
        invoice_date=inv_date if is_purchase else None)
    return GstDetailInput(
        party_invoice_no=no,
        party_invoice_date=inv_date if is_purchase else None,
        external_invoice_no=None if is_purchase else number,
        place_of_supply=pos, party_gstin=gstin or None,
        gst_detail_status=status, lines=derived.lines)
