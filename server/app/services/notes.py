"""Credit / debit notes: resolving the invoice a note is against, the live-note
limits at save and at post, the note list + balance of an invoice, and the
"original has live notes" refusal of cancel/reverse (plan 0018 Phase B,
ADR-0039).

The rules are the pure ``app.domain.notes``; this module loads the rows they
need through the repository ports (ORM-free, P3) and runs inside the caller's
one transaction.

A note is **live** when it is ``posted`` and has not been reversed (a cancelled
note's status is ``cancelled``, so it no longer counts). Live notes — plus the
one being saved/posted — must stay inside the original's per-rate GST lines and
per-item quantities. At post the original's row is locked ``FOR UPDATE`` first,
so two notes (or a note and a cancel/reverse of the invoice) cannot both pass
on stale numbers.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date as date_t
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from app.domain import gst_detail as gd
from app.domain import notes as nt
from app.domain import stock as sd
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.company_repo import CompanyRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.stock_repo import StockRepo
from app.ports.voucher_repo import VoucherRepo

NoteRefused = nt.NoteRefused
_INVOICE_NATURES = ("sales", "purchase")


@dataclass(frozen=True)
class NotePorts:
    voucher_repo: VoucherRepo
    ledger_repo: LedgerRepo
    company_repo: CompanyRepo


def is_live(v: dto.Voucher) -> bool:
    """A posted note that has not been reversed."""
    return v.status == "posted" and v.reversal_voucher_id is None


def party_ledger_id(voucher: dto.Voucher, ledger_repo: LedgerRepo
                    ) -> Optional[uuid.UUID]:
    """The party (customer / supplier) ledger of a voucher: its first line on a
    ledger that belongs to a party."""
    for ln in voucher.lines:
        led = ledger_repo.get(ln.ledger_id)
        if led is not None and led.party_id is not None:
            return led.id
    return None


def _kind_word(nature: str) -> str:
    return "Sales" if nature == "sales" else "Purchase"


def validate_original(kind: str, original: dto.Voucher, *,
                      company_id: uuid.UUID, party_ledger: Optional[uuid.UUID],
                      ledger_repo: LedgerRepo) -> None:
    """The B-C3 conditions on ``against_voucher_id`` (all → ``NoteRefused``,
    a 409): a posted, not cancelled, not reversed Sales (credit note) /
    Purchase (debit note) voucher of the same company and the same party."""
    want = nt.ORIGINAL_NATURE[kind]
    ref = original.number or "that voucher"
    if original.company_id != company_id or original.nature != want:
        raise NoteRefused(
            f"A {nt.NOTE_NAME[kind]} can only be issued against a "
            f"{_kind_word(want)} invoice")
    if original.status != "posted":
        raise NoteRefused(
            f"{ref} is {original.status}; a {nt.NOTE_NAME[kind]} needs a "
            f"posted {_kind_word(want).lower()} invoice")
    if original.reversal_voucher_id is not None:
        raise NoteRefused(
            f"{ref} has been reversed; a {nt.NOTE_NAME[kind]} needs a live "
            f"{_kind_word(want).lower()} invoice")
    if party_ledger is None or \
            party_ledger_id(original, ledger_repo) != party_ledger:
        raise NoteRefused(f"{ref} is not an invoice of this party")


def invoice_date_of(original: dto.Voucher) -> date_t:
    """The original's invoice date: the supplier's date on a purchase when
    known, else our voucher date."""
    if original.nature == "purchase" and original.party_invoice_date:
        return original.party_invoice_date
    return original.date


def invoice_no_of(original: dto.Voucher) -> Optional[str]:
    """The original's invoice no. (a purchase without a supplier no. falls back
    to our own number, so a note always names its original)."""
    return (gd.invoice_no(original.nature, original.party_invoice_no,
                          original.external_invoice_no, original.number)
            or original.number)


def _items_of(v: dto.Voucher) -> Dict[uuid.UUID, nt.OriginalItem]:
    out: Dict[uuid.UUID, nt.OriginalItem] = {}
    for x in v.items:
        if x.is_contra:
            continue
        cur = out.get(x.stock_item_id)
        out[x.stock_item_id] = nt.OriginalItem(
            name=(cur.name if cur else x.item_name) or "item",
            unit=(cur.unit if cur else x.unit),
            qty=(cur.qty if cur else ZERO) + x.qty,
            gst_rate=(cur.gst_rate if cur else x.gst_rate),
            cess_rate=(cur.cess_rate if cur else x.cess_rate))
    return out


def original_facts(original: dto.Voucher, ports: NotePorts, *,
                   exclude_id: Optional[uuid.UUID] = None
                   ) -> nt.OriginalFacts:
    """The invoice a note is against, with what every other live note already
    used (``exclude_id`` leaves the note being posted out of that)."""
    if not original.gst_lines:
        raise NoteRefused(
            f"{original.number} has no GST detail, so a note cannot be "
            f"checked against it")
    company = ports.company_repo.get(original.company_id)
    used_rates: Dict[Decimal, nt.Amounts] = {}
    used_qty: Dict[uuid.UUID, Decimal] = {}
    for n in ports.voucher_repo.notes_against(original.id):
        if n.id == exclude_id or not is_live(n):
            continue
        for rate, a in nt.by_rate(n.gst_lines).items():
            used_rates[rate] = used_rates.get(rate, nt.Amounts()) + a
        for item_id, q in nt.qty_by_item(
                (x.stock_item_id, x.qty) for x in n.items
                if not x.is_contra).items():
            used_qty[item_id] = used_qty.get(item_id, ZERO) + q
    return nt.OriginalFacts(
        id=original.id, number=original.number or "", nature=original.nature,
        date=original.date, invoice_no=invoice_no_of(original),
        invoice_date=invoice_date_of(original),
        place_of_supply=original.place_of_supply,
        split=nt.split_of(original.gst_lines, original.place_of_supply,
                          (company.state_code if company else None)),
        party_ledger_id=party_ledger_id(original, ports.ledger_repo),
        rates=nt.by_rate(original.gst_lines), items=_items_of(original),
        used_rates=used_rates, used_qty=used_qty,
        reverse_charge=bool(original.reverse_charge))


def resolve_original(kind: str, original_id: uuid.UUID, *,
                     company_id: uuid.UUID, party_ledger: uuid.UUID,
                     ports: NotePorts) -> nt.OriginalFacts:
    """Load + validate the invoice for a note being previewed/saved (404 for an
    id that is not in the company is the caller's: ``None`` raises
    ``LookupError``)."""
    original = ports.voucher_repo.get(original_id)
    if original is None or original.company_id != company_id:
        raise LookupError(original_id)
    validate_original(kind, original, company_id=company_id,
                      party_ledger=party_ledger, ledger_repo=ports.ledger_repo)
    return original_facts(original, ports)


def check_limits(kind: str, original: nt.OriginalFacts, lines: Sequence,
                 items: Sequence[tuple],
                 names: Optional[dict] = None) -> Optional[str]:
    """B-C4 on a note's GST ``lines`` and ``items`` = [(stock_item_id, qty)]
    (``None`` when within every limit)."""
    return nt.limit_violation(kind, original, nt.by_rate(lines),
                              nt.qty_by_item(items), names)


# --- post-time re-check ----------------------------------------------------------
def check_post(voucher: dto.Voucher, lines: Sequence, ports: NotePorts) -> None:
    """Re-check a note against its original just before it is posted, against
    the notes posted since it was saved (B-C4). ``lines`` are the note's GST
    lines (stored ones, else the ones derived at post). Raises
    ``NoteRefused``."""
    if voucher.against_voucher_id is None:
        return
    kind = voucher.nature
    original = ports.voucher_repo.lock_row(voucher.against_voucher_id)
    if original is None:
        raise NoteRefused("The invoice this note is against no longer exists")
    validate_original(kind, original, company_id=voucher.company_id,
                      party_ledger=party_ledger_id(voucher, ports.ledger_repo),
                      ledger_repo=ports.ledger_repo)
    facts = original_facts(original, ports, exclude_id=voucher.id)
    if voucher.date < facts.invoice_date:
        raise NoteRefused(
            f"The note's date cannot be before the original invoice date "
            f"({facts.invoice_date.isoformat()})")
    names = {x.stock_item_id: x.item_name for x in voucher.items
             if x.item_name}
    msg = check_limits(
        kind, facts, lines,
        [(x.stock_item_id, x.qty) for x in voucher.items if not x.is_contra],
        names)
    if msg:
        raise NoteRefused(msg)


# --- cancel / reverse of an invoice that has notes --------------------------------
def refuse_if_live_notes(original: dto.Voucher, voucher_repo: VoucherRepo
                         ) -> None:
    """An invoice with live notes cannot be cancelled or reversed (B-C4):
    ``"S0004 has credit note CN0001; cancel the note first"``. Locks the
    invoice row first so a note being posted at the same moment is seen."""
    if original.nature not in _INVOICE_NATURES:
        return
    voucher_repo.lock_row(original.id)
    live = [n for n in voucher_repo.notes_against(original.id) if is_live(n)]
    if not live:
        return
    nums = ", ".join(n.number or "(unnumbered)" for n in live)
    noun = nt.NOTE_NAME[live[0].nature]
    if len(live) > 1:
        raise NoteRefused(
            f"{original.number} has {noun}s {nums}; cancel the notes first")
    raise NoteRefused(
        f"{original.number} has {noun} {nums}; cancel the note first")


# --- the invoice's detail: its notes and what is left ------------------------------
def _money(x: Decimal) -> str:
    return str(quantize_money(x))


def note_row(n: dto.Voucher) -> dict:
    a = list(nt.by_rate(n.gst_lines).values())
    taxable = sum((x.taxable for x in a), ZERO)
    tax = sum((x.tax for x in a), ZERO)
    return {"id": str(n.id), "number": n.number, "type": n.nature,
            "date": n.date.isoformat(), "status": n.status,
            "taxable": _money(taxable), "tax": _money(tax)}


def detail_extras(voucher: dto.Voucher, ports: NotePorts) -> Optional[dict]:
    """``notes`` + ``note_balance`` for the detail of a Sales/Purchase voucher
    (B-C6); None for every other voucher. ``note_balance`` is null unless the
    invoice is posted and live (nothing can be credited against it otherwise)
    or has no GST detail."""
    if voucher.nature not in _INVOICE_NATURES:
        return None
    rows = ports.voucher_repo.notes_against(voucher.id)
    balance = None
    if (voucher.status == "posted" and voucher.reversal_voucher_id is None
            and voucher.gst_lines):
        balance = nt.balance(original_facts(voucher, ports))
    return {"notes": [note_row(n) for n in rows], "note_balance": balance}


def balance_of(original: nt.OriginalFacts) -> dict:
    return nt.balance(original)
