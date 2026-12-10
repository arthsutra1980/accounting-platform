"""Credit / debit notes as GST documents (plan 0018 Phase B, ADR-0039). Pure: no
ORM, no I/O; ``Decimal`` money through ``app.domain.money`` (ADR-0021).

A **credit note** goes to a customer (sales return / price cut): it reduces a
Sales invoice. A **debit note** goes to a supplier (purchase return): it reduces
a Purchase invoice. Neither is a cancel/reverse (those are bookkeeping
corrections, ``services/corrections.py``) — a note is its own numbered document
with its own GST detail lines, stored **positive** (the voucher type says they
reduce).

This module owns the rules that are not arithmetic of one entry:

  * ``OriginalFacts`` — what the composer / limit check needs to know about the
    invoice a note is against (its GST lines, items, split and what live notes
    have already used);
  * ``limit_violation`` — the B-C4 limits: per GST rate (taxable and each tax
    head) and per stock item (qty), summed over every live note plus this one;
  * ``balance`` — the B-C6 ``note_balance`` (what is still creditable / debitable);
  * ``time_limit_warning`` — the 30 November rule of the GST law (warning only);
  * ``inr`` — rupee text for the user-facing messages.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date as date_t
from decimal import Decimal
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import stock as sd
from .money import ZERO, quantize_money

KIND_CREDIT_NOTE = "credit_note"
KIND_DEBIT_NOTE = "debit_note"
NOTE_KINDS = (KIND_CREDIT_NOTE, KIND_DEBIT_NOTE)
NOTE_REASONS = ("return", "price_change", "other")

# the invoice nature a note kind is issued against
ORIGINAL_NATURE = {KIND_CREDIT_NOTE: "sales", KIND_DEBIT_NOTE: "purchase"}
# ... and the verb the messages use
_VERB = {KIND_CREDIT_NOTE: "credit", KIND_DEBIT_NOTE: "debit"}
NOTE_NAME = {KIND_CREDIT_NOTE: "credit note", KIND_DEBIT_NOTE: "debit note"}

HEADS = ("igst", "cgst", "sgst", "cess")       # cess: plan 0018 E-C3
_HEAD_LABEL = {"igst": "IGST", "cgst": "CGST", "sgst": "SGST",
               "cess": "Cess"}


class NoteRefused(ValueError):
    """A note that cannot be saved or posted (→ 409; the message is for the
    user)."""


# ---------------------------------------------------------------------------
def inr(amount: Decimal) -> str:
    """``3000`` → ``"3,000.00"``, ``1234567.5`` → ``"12,34,567.50"``
    (Indian digit grouping)."""
    q = quantize_money(amount)
    sign = "-" if q < ZERO else ""
    whole, _, frac = f"{abs(q):f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts: List[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}{whole}.{frac or '00'}"


@dataclass(frozen=True)
class Amounts:
    """Taxable value and the tax heads (incl. cess) of one GST rate."""
    taxable: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO

    def __add__(self, o: "Amounts") -> "Amounts":
        return Amounts(self.taxable + o.taxable, self.igst + o.igst,
                       self.cgst + o.cgst, self.sgst + o.sgst,
                       self.cess + o.cess)

    def __sub__(self, o: "Amounts") -> "Amounts":
        return Amounts(self.taxable - o.taxable, self.igst - o.igst,
                       self.cgst - o.cgst, self.sgst - o.sgst,
                       self.cess - o.cess)

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess


def by_rate(lines: Iterable) -> Dict[Decimal, Amounts]:
    """Σ per GST rate of GST lines (objects with ``gst_rate``,
    ``taxable_value``, ``igst``, ``cgst``, ``sgst``)."""
    out: Dict[Decimal, Amounts] = {}
    for x in lines:
        out[x.gst_rate] = out.get(x.gst_rate, Amounts()) + Amounts(
            quantize_money(x.taxable_value), quantize_money(x.igst),
            quantize_money(x.cgst), quantize_money(x.sgst),
            quantize_money(getattr(x, "cess", None) or ZERO))
    return out


def qty_by_item(rows: Iterable[Tuple[uuid.UUID, Decimal]]
                ) -> Dict[uuid.UUID, Decimal]:
    out: Dict[uuid.UUID, Decimal] = {}
    for item_id, qty in rows:
        out[item_id] = out.get(item_id, ZERO) + qty
    return out


@dataclass(frozen=True)
class OriginalItem:
    """What one stock item had on the original invoice."""
    name: str
    unit: str
    qty: Decimal
    gst_rate: Optional[Decimal] = None     # the rate the original used
    cess_rate: Optional[Decimal] = None    # its cess % (plan 0018 E-C3)


@dataclass(frozen=True)
class OriginalFacts:
    """The invoice a note is against, with what live notes already used. ``split``
    is ``cgst_sgst`` / ``igst`` (copied by the note); ``invoice_date`` is the
    original's invoice date (the supplier's for a purchase)."""
    id: uuid.UUID
    number: str
    nature: str                              # sales | purchase
    date: date_t
    invoice_no: Optional[str]
    invoice_date: date_t
    place_of_supply: Optional[str]
    split: str
    party_ledger_id: Optional[uuid.UUID]
    rates: Mapping[Decimal, Amounts]         # the original's GST lines per rate
    items: Mapping[uuid.UUID, OriginalItem] = field(default_factory=dict)
    used_rates: Mapping[Decimal, Amounts] = field(default_factory=dict)
    used_qty: Mapping[uuid.UUID, Decimal] = field(default_factory=dict)
    reverse_charge: bool = False             # plan 0018 E-C3: a DN follows it

    def left_by_rate(self) -> Dict[Decimal, Amounts]:
        return {r: a - self.used_rates.get(r, Amounts())
                for r, a in self.rates.items()}

    def left_qty(self) -> Dict[uuid.UUID, Decimal]:
        return {i: x.qty - self.used_qty.get(i, ZERO)
                for i, x in self.items.items()}


def split_of(lines: Iterable, place_of_supply: Optional[str],
             company_state: Optional[str]) -> str:
    """The tax split of an invoice: IGST when any of its lines carries IGST,
    CGST+SGST when any carries CGST/SGST; a nil-rated invoice (no tax at all)
    by its place of supply against the company's state."""
    lines = list(lines)
    if any(x.igst != ZERO for x in lines):
        return "igst"
    if any(x.cgst != ZERO or x.sgst != ZERO for x in lines):
        return "cgst_sgst"
    if place_of_supply and company_state and place_of_supply != company_state:
        return "igst"
    return "cgst_sgst"


# ---------------------------------------------------------------------------
# limits (B-C4)
# ---------------------------------------------------------------------------
def _plain(q: Decimal) -> str:
    t = sd.fmt_qty(q)
    return t.rstrip("0").rstrip(".") if "." in t else t


def limit_violation(kind: str, original: OriginalFacts,
                    new_rates: Mapping[Decimal, Amounts],
                    new_qty: Mapping[uuid.UUID, Decimal],
                    names: Optional[Mapping[uuid.UUID, str]] = None
                    ) -> Optional[str]:
    """The first B-C4 breach of a note whose lines are ``new_rates`` (per GST
    rate) and ``new_qty`` (per stock item), added to the live notes already
    against ``original`` — else None. The message names the rate/item and what
    is left (``names`` = item names, for an item that is not on the original)."""
    verb, num = _VERB[kind], original.number
    left = original.left_by_rate()
    for rate in sorted(new_rates):
        want = new_rates[rate]
        if rate not in original.rates:
            return f"{sd.fmt_gst(rate)}% is not a GST rate on {num}"
        rem = left[rate]
        if want.taxable > rem.taxable:
            return (f"Only ₹{inr(rem.taxable)} taxable at {sd.fmt_gst(rate)}% "
                    f"is left to {verb} on {num}")
        for head in HEADS:
            if getattr(want, head) > getattr(rem, head):
                return (f"Only ₹{inr(getattr(rem, head))} "
                        f"{_HEAD_LABEL[head]} at {sd.fmt_gst(rate)}% is left "
                        f"to {verb} on {num}")
    left_qty = original.left_qty()
    for item_id, qty in new_qty.items():
        it = original.items.get(item_id)
        if it is None:
            name = (names or {}).get(item_id) or "This item"
            return f"{name} is not on {num}"
        if qty > left_qty[item_id]:
            return (f"Only {_plain(max(left_qty[item_id], ZERO))} {it.unit} of "
                    f"{it.name} is left to return on {num}")
    return None


def balance(original: OriginalFacts) -> dict:
    """The B-C6 ``note_balance`` of an original: the GST rates with something
    left (taxable, IGST, CGST, SGST) and the items with quantity left."""
    by = []
    for rate, rem in sorted(original.left_by_rate().items()):
        if rem.taxable <= ZERO and rem.tax <= ZERO:
            continue
        by.append({"gst_rate": sd.fmt_gst(rate),
                   "taxable": str(max(rem.taxable, ZERO)),
                   "igst": str(max(rem.igst, ZERO)),
                   "cgst": str(max(rem.cgst, ZERO)),
                   "sgst": str(max(rem.sgst, ZERO)),
                   "cess": str(max(rem.cess, ZERO))})
    items = []
    for item_id, qty in original.left_qty().items():
        if qty > ZERO:
            items.append({"stock_item_id": str(item_id),
                          "name": original.items[item_id].name,
                          "qty": sd.fmt_qty(qty)})
    items.sort(key=lambda x: x["name"].casefold())
    return {"by_rate": by, "items": items}


# ---------------------------------------------------------------------------
TIME_LIMIT_WARNING = ("Past the GST time limit for notes on this invoice "
                      "(30 Nov after its financial year)")


def time_limit_deadline(invoice_date: date_t) -> date_t:
    """30 November following the end of the financial year of the invoice
    (FY runs 1 Apr – 31 Mar)."""
    fy_end_year = invoice_date.year + (1 if invoice_date.month >= 4 else 0)
    return date_t(fy_end_year, 11, 30)


def time_limit_warning(invoice_date: Optional[date_t],
                       note_date: date_t) -> Optional[str]:
    if invoice_date is not None and note_date > time_limit_deadline(
            invoice_date):
        return TIME_LIMIT_WARNING
    return None


def clamp_final_tax(rem: Amounts, taxable: Decimal, cgst: Decimal,
                    sgst: Decimal, igst: Decimal, cess: Optional[Decimal] = None
                    ) -> Tuple[Decimal, ...]:
    """A money-only note that credits the *whole* taxable value still left at a
    rate may not claim more tax than is left (rounding one paisa each way
    across several partial notes): its tax heads are pulled down to what is
    left. Any other note is returned as computed. With ``cess`` (plan 0018
    E3) a fourth value — the cess, clamped the same way — is returned."""
    if taxable != rem.taxable:
        out = (cgst, sgst, igst)
        return out if cess is None else out + (cess,)
    out = (min(cgst, rem.cgst), min(sgst, rem.sgst), min(igst, rem.igst))
    return out if cess is None else out + (min(cess, rem.cess),)
