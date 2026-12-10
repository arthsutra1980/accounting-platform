"""Guided manual entry composer (plan 0009 BE5, contract C4 + C6, ADR-0027).

Pure (no ORM, no I/O — P3/P4): the server — never the client — turns an
**EntryIntent** (Sales / Purchase / Receipt / Payment) into balanced Dr/Cr lines
and the GST split. Two steps, so the API layer can resolve ids in between:

  1. ``parse_intent(raw)`` validates the request body by type (required fields,
     amounts > 0, allowed GST rate, place of supply, ids are UUIDs, ISO date)
     and returns an ``EntryIntent``. Fields irrelevant to the type are ignored.
  2. ``compose(intent, facts)`` checks the resolved facts (ledger kind per slot,
     date inside the FY, a usable state code for ``auto`` place of supply) and
     returns the C4 ``preview`` dict.

Every rule violation raises ``EntryError`` (→ 422 with a message naming the
field). Money is ``Decimal`` end-to-end through ``app.domain.money`` (HALF_UP,
ADR-0021); there is no float anywhere in this module.

C6 (normative): ``cgst = sgst = q(T×r/200)`` intra, ``igst = q(T×r/100)`` inter;
``invoice_total`` = whole-rupee HALF_UP of ``T + taxes``; ``round_off`` =
``invoice_total − exact``. Sales: Dr party total, Cr nominal T, Cr taxes,
round_off >0 Cr / <0 Dr. Purchase: Dr nominal T, Dr taxes, round_off >0 Dr /
<0 Cr, Cr party total. Zero tax / round-off lines are omitted.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date as date_t
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Mapping, Optional

from . import coa, config
from . import gst_detail as gd
from . import notes as nt
from . import stock as sd
from .money import ZERO, quantize_money, round_to_rupee

ENTRY_TYPES = ("sales", "purchase", "receipt", "payment", "credit_note",
               "debit_note")
NOTE_TYPES = nt.NOTE_KINDS
GST_RATES = tuple(Decimal(x) for x in ("0", "0.25", "3", "5", "12", "18", "28",
                                       "40"))
PLACES_OF_SUPPLY = ("auto", "intra", "inter")
PAY_TO = ("party", "expense")
SPLIT_CGST_SGST = "cgst_sgst"
SPLIT_IGST = "igst"

# The largest amount NUMERIC(18,2) holds.
_MAX_MONEY = Decimal("9999999999999999.99")

# Slot → which ledger kinds may fill it, per type (contract C4).
_PARTY_KIND = {"sales": "customer", "purchase": "supplier",
               "receipt": "customer", "payment": "supplier",
               "credit_note": "customer", "debit_note": "supplier"}
_CASH_BANK_KINDS = ("cash", "bank")

_TYPE_NAME = {"sales": "Sales", "purchase": "Purchase", "receipt": "Receipt",
              "payment": "Payment", "credit_note": "Credit note",
              "debit_note": "Debit note"}
VOUCHER_TYPE_CODE = {"sales": "SALES", "purchase": "PURCHASE",
                     "receipt": "RECEIPT", "payment": "PAYMENT",
                     "credit_note": "CREDIT_NOTE", "debit_note": "DEBIT_NOTE"}

_NOTES = {
    "sales": ("Customer owes the full value incl. GST. Sales credited with "
              "taxable only; GST is a liability."),
    "purchase": ("Supplier is owed the full value incl. GST. Purchases debited "
                 "with taxable only; input GST is claimable credit."),
    "credit_note": ("Customer owes less by the full value incl. GST. Sales "
                    "are debited with the taxable value; output GST "
                    "liability is reduced."),
    "debit_note": ("Supplier is owed less by the full value incl. GST. "
                   "Purchases are credited with the taxable value; input GST "
                   "credit is reduced."),
    "receipt": ("Money comes into cash/bank; the customer owes you less."),
    "payment_party": ("Money leaves cash/bank; you owe the supplier less."),
    "payment_expense": ("Money leaves cash/bank; the expense is recorded."),
}


# Under inward reverse charge (plan 0018 E-C3) the supplier is owed the taxable
# value only; we owe the tax to the government and claim it as input credit.
_NOTES_RCM = {
    "purchase": ("Reverse charge: the supplier is owed the taxable value only. "
                 "GST is payable by you (Output GST (RCM)) and claimable as "
                 "input credit (Input GST (RCM)) once paid."),
    "debit_note": ("Reverse charge: the supplier is owed less by the taxable "
                   "value. The RCM tax payable and its input credit are both "
                   "reduced."),
}


class EntryError(ValueError):
    """An intent that cannot be composed (→ 422; the message names the field)."""


MAX_ITEM_LINES = 100
EITHER_ITEMS = "Send either items or taxable value, not both"
_ITEM_KEYS = {"stock_item_id", "qty", "rate", "gst_rate", "cess_rate"}


@dataclass(frozen=True)
class ItemIntent:
    """One item line of a Sales/Purchase "With items" intent (plan 0012 S5).
    ``gst_rate`` None ⇒ the item's own rate."""
    stock_item_id: uuid.UUID
    qty: Decimal
    rate: Decimal
    gst_rate: Optional[Decimal] = None
    cess_rate: Optional[Decimal] = None     # None ⇒ the item's own (E-C3)


@dataclass(frozen=True)
class ItemFact:
    """What the composer needs to know about one resolved stock item."""
    id: uuid.UUID
    name: str
    unit: str
    gst_rate: Decimal
    hsn_sac: Optional[str] = None
    cess_rate: Optional[Decimal] = None     # plan 0018 E-C1 (None = no cess)


@dataclass(frozen=True)
class EntryIntent:
    type: str
    fy_id: uuid.UUID
    date: date_t
    narration: Optional[str]
    party_ledger_id: Optional[uuid.UUID] = None
    taxable_value: Optional[Decimal] = None
    gst_rate: Optional[Decimal] = None
    place_of_supply: str = "auto"
    amount: Optional[Decimal] = None
    cash_bank_ledger_id: Optional[uuid.UUID] = None
    pay_to: Optional[str] = None
    expense_ledger_id: Optional[uuid.UUID] = None
    items: Optional[tuple] = None             # of ItemIntent (plan 0012 S5)
    # plan 0018 A-C1: GST invoice identity (purchase / sales only)
    party_invoice_no: Optional[str] = None
    party_invoice_date: Optional[date_t] = None
    external_invoice_no: Optional[str] = None
    # plan 0018 B-C3: credit / debit notes
    against_voucher_id: Optional[uuid.UUID] = None
    original_invoice_no: Optional[str] = None
    original_invoice_date: Optional[date_t] = None
    note_reason: Optional[str] = None
    # plan 0018 E-C3: inward reverse charge as sent (None = omitted: a purchase
    # takes the supplier's default, a debit note its invoice's)
    reverse_charge: Optional[bool] = None
    # plan 0018 E-C3: money-only ad-valorem cess % (0 = none)
    cess_rate: Decimal = ZERO

    @property
    def has_items(self) -> bool:
        return bool(self.items)

    @property
    def is_invoice(self) -> bool:
        return self.type in ("sales", "purchase")

    @property
    def is_note(self) -> bool:
        return self.type in NOTE_TYPES

    @property
    def is_gst_doc(self) -> bool:
        """A sales/purchase invoice or a credit/debit note: composed from a
        taxable value (or items) and a GST rate."""
        return self.is_invoice or self.is_note

    @property
    def direction(self) -> Optional[str]:
        """``sales`` for a sales invoice / credit note, ``purchase`` for a
        purchase invoice / debit note (which nominal and tax heads it uses)."""
        return gd.direction(self.type)

    @property
    def party_on_debit(self) -> bool:
        """Sales and debit notes debit the party; purchases and credit notes
        credit it."""
        return self.type in ("sales", "debit_note")

    def ledger_slots(self) -> Dict[str, uuid.UUID]:
        """slot name → ledger id the caller must resolve (party / cash_bank /
        expense), only those the type uses."""
        slots: Dict[str, uuid.UUID] = {}
        if self.party_ledger_id is not None:
            slots["party"] = self.party_ledger_id
        if self.cash_bank_ledger_id is not None:
            slots["cash_bank"] = self.cash_bank_ledger_id
        if self.expense_ledger_id is not None:
            slots["expense"] = self.expense_ledger_id
        return slots

    @property
    def nominal_rate(self):
        """The GST rate as ``coa`` / ``masters_seed`` nominal resolvers expect
        (``18`` or ``Decimal("0.25")``)."""
        return _rate_for_name(self.gst_rate)

    def nominal_spec(self) -> Optional[coa.NominalSpec]:
        """The per-rate nominal ledger spec (sales/purchase), else None."""
        if self.direction == "sales":
            return coa.sales_nominal(_rate_for_name(self.gst_rate))
        if self.direction == "purchase":
            return coa.purchase_nominal(_rate_for_name(self.gst_rate))
        return None


@dataclass(frozen=True)
class LedgerFact:
    """What the composer needs to know about one resolved ledger."""
    id: uuid.UUID
    name: str
    kind: str
    state_code: str = ""          # the linked party's state code, if any
    is_control: bool = False      # SUNDRY_DEBTORS / SUNDRY_CREDITORS: never a party
    gstin: str = ""               # the linked party's GSTIN, if any (plan 0018)
    registration_type: str = ""   # the linked party's registration type
    reverse_charge_default: bool = False  # the supplier's RCM default (E-C1)


@dataclass(frozen=True)
class EntryFacts:
    """Everything resolved from the database for one intent."""
    fy_start: date_t
    fy_end: date_t
    fy_label: str
    company_state_code: str
    voucher_type_id: uuid.UUID
    voucher_type_name: str
    slots: Mapping[str, LedgerFact]                 # party / cash_bank / expense
    system: Mapping[str, LedgerFact] = field(default_factory=dict)  # by code
    nominal: Optional[LedgerFact] = None            # None ⇒ will_create
    nominal_name: str = ""
    # plan 0012 S5 ("With items"): item facts by id; nominals per GST rate
    # (None ⇒ will_create) and their names
    item_facts: Mapping[uuid.UUID, ItemFact] = field(default_factory=dict)
    nominals: Mapping[Decimal, Optional[LedgerFact]] = field(
        default_factory=dict)
    nominal_names: Mapping[Decimal, str] = field(default_factory=dict)
    # plan 0018 B: the invoice a note is against (with what live notes used)
    original: Optional[nt.OriginalFacts] = None
    stock_enabled: bool = True
    # plan 0018 E-C2: on-demand system ledgers (RCM / cess heads) the company
    # does not have yet, code → the name they will be created with
    system_names: Mapping[str, str] = field(default_factory=dict)


def nominal_spec_for(etype: str, rate: Decimal) -> coa.NominalSpec:
    """The per-rate nominal ledger spec of a sales/purchase entry (a credit
    note uses the sales nominal, a debit note the purchase one)."""
    r = _rate_for_name(rate)
    return (coa.sales_nominal(r) if gd.direction(etype) == "sales"
            else coa.purchase_nominal(r))


# ---------------------------------------------------------------------------
# step 1 — parse
# ---------------------------------------------------------------------------
def _rate_for_name(rate: Optional[Decimal]):
    """The rate as ``coa``'s nominal-name helpers expect: an int when whole
    (``18``), else the normalised Decimal (``0.25``)."""
    r = rate if rate is not None else ZERO
    return int(r) if r == r.to_integral_value() else r.normalize()


def _missing(name: str, etype: str) -> EntryError:
    return EntryError(f"{name} is required for a {etype} entry")


def _text(raw: Mapping[str, Any], name: str) -> Optional[str]:
    v = raw.get(name)
    if v is None:
        return None
    if not isinstance(v, str):
        raise EntryError(f"{name} must be a string")
    v = v.strip()
    return v or None


def _uuid(raw: Mapping[str, Any], name: str, etype: str,
          required: bool = True) -> Optional[uuid.UUID]:
    v = _text(raw, name)
    if v is None:
        if required:
            raise _missing(name, etype)
        return None
    try:
        return uuid.UUID(v)
    except ValueError as exc:
        raise EntryError(f"{name} must be a UUID") from exc


def _decimal(raw: Mapping[str, Any], name: str, etype: str) -> Decimal:
    v = raw.get(name)
    if v is None or (isinstance(v, str) and not v.strip()):
        raise _missing(name, etype)
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise EntryError(f"{name} must be a decimal string like \"100.00\"")
    try:
        d = Decimal(v.strip() if isinstance(v, str) else v)
    except InvalidOperation as exc:
        raise EntryError(f"{name} must be a decimal string like \"100.00\"") from exc
    if not d.is_finite():
        raise EntryError(f"{name} must be a finite number")
    return d


def _money(raw: Mapping[str, Any], name: str, etype: str) -> Decimal:
    d = _decimal(raw, name, etype)
    if d <= ZERO:
        raise EntryError(f"{name} must be greater than 0")
    if d != quantize_money(d):
        raise EntryError(f"{name} must have at most 2 decimal places")
    if d > _MAX_MONEY:
        raise EntryError(f"{name} is too large")
    return quantize_money(d)


def _parse_items(raw: Any) -> tuple:
    if not isinstance(raw, list) or not raw:
        raise EntryError("items must be a list of 1 to 100 lines")
    if len(raw) > MAX_ITEM_LINES:
        raise EntryError("items must be a list of 1 to 100 lines")
    out = []
    for i, ln in enumerate(raw):
        f = f"items[{i}]"
        if not isinstance(ln, dict):
            raise EntryError(f"{f} must be an object")
        unknown = sorted(set(ln) - _ITEM_KEYS)
        if unknown:
            raise EntryError(f"{f}: unknown field(s): {', '.join(unknown)}")
        sid = ln.get("stock_item_id")
        try:
            item_id = uuid.UUID(sid) if isinstance(sid, str) else None
        except ValueError:
            item_id = None
        if item_id is None:
            raise EntryError(f"{f}.stock_item_id must be a UUID")
        try:
            qty = sd.parse_qty(ln.get("qty"), f"{f}.qty")
            rate = sd.parse_rate(ln.get("rate"), f"{f}.rate")
            gst = (None if ln.get("gst_rate") is None
                   else sd.parse_gst_rate(ln.get("gst_rate"), f"{f}.gst_rate"))
            cess = sd.parse_cess_rate(ln.get("cess_rate"), f"{f}.cess_rate")
        except sd.StockInputError as exc:
            raise EntryError(str(exc)) from exc
        if qty * rate > _MAX_MONEY:
            raise EntryError(f"{f}: qty × rate is too large")
        out.append(ItemIntent(stock_item_id=item_id, qty=qty, rate=rate,
                              gst_rate=gst, cess_rate=cess))
    return tuple(out)


def _invoice_no(raw: Mapping[str, Any], name: str) -> Optional[str]:
    v = _text(raw, name)
    if v is None:
        return None
    if len(v) > gd.INVOICE_NO_MAX:
        raise EntryError(f"{name} must be at most {gd.INVOICE_NO_MAX} "
                         f"characters")
    if not v.isprintable():
        raise EntryError(f"{name} has a character that can't be used")
    return v


def parse_party_invoice_date(value: Any, entry_date: date_t,
                             name: str = "party_invoice_date"
                             ) -> Optional[date_t]:
    """ISO date, not after the entry date; blank → None."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise EntryError(f"{name} must be a string")
    value = value.strip()
    if not value:
        return None
    try:
        d = date_t.fromisoformat(value)
    except ValueError as exc:
        raise EntryError(f"{name} must be an ISO date (YYYY-MM-DD)") from exc
    if d > entry_date:
        raise EntryError(f"{name} cannot be after the entry date")
    return d


def parse_identity(raw: Mapping[str, Any], etype: str,
                   entry_date: date_t) -> dict:
    """The GST identity fields of an intent / draft edit (A-C1): purchase →
    ``party_invoice_no`` + ``party_invoice_date`` (a debit note: the supplier's
    credit-note no./date, both optional); sales → ``external_invoice_no``;
    ignored for every other type."""
    if etype in ("purchase", "debit_note"):
        return {"party_invoice_no": _invoice_no(raw, "party_invoice_no"),
                "party_invoice_date": parse_party_invoice_date(
                    raw.get("party_invoice_date"), entry_date)}
    if etype == "sales":
        return {"external_invoice_no": _invoice_no(raw,
                                                   "external_invoice_no")}
    return {}


def _parse_note_fields(raw: Mapping[str, Any], etype: str,
                       entry_date: date_t) -> dict:
    """``against_voucher_id`` / ``original_invoice_no`` / ``original_invoice_date``
    / ``note_reason`` of a credit / debit note (B-C3): the reason is required;
    the original's invoice no. and date are required when no ``against_voucher_id``
    is given and ignored (taken from the original) when it is."""
    reason = _text(raw, "note_reason")
    if reason is None:
        raise _missing("note_reason", etype)
    if reason not in nt.NOTE_REASONS:
        raise EntryError(
            f"note_reason must be one of {', '.join(nt.NOTE_REASONS)}")
    against = _uuid(raw, "against_voucher_id", etype, required=False)
    out = {"note_reason": reason, "against_voucher_id": against}
    if against is not None:
        return out
    no = _invoice_no(raw, "original_invoice_no")
    if no is None:
        raise EntryError("original_invoice_no is required when the note is "
                         "not against an invoice in the books")
    d_raw = _text(raw, "original_invoice_date")
    if d_raw is None:
        raise EntryError("original_invoice_date is required when the note is "
                         "not against an invoice in the books")
    try:
        d = date_t.fromisoformat(d_raw)
    except ValueError as exc:
        raise EntryError(
            "original_invoice_date must be an ISO date (YYYY-MM-DD)") from exc
    if d > entry_date:
        raise EntryError("date cannot be before the original invoice date "
                         f"({d.isoformat()})")
    out.update(original_invoice_no=no, original_invoice_date=d)
    return out


RCM_ON_SALES = "reverse charge on sales is not supported"
CESS_PER_ITEM = ("cess_rate goes on each item line (items[].cess_rate) when "
                 "sending items")
RCM_DEBIT_NOTE = "a debit note follows its invoice's reverse charge"
RCM_SUPPLIER_WARNING = "this supplier is usually under reverse charge"


def _parse_reverse_charge(raw: Mapping[str, Any], etype: str
                          ) -> Optional[bool]:
    """E-C3: ``reverse_charge`` is a bool; ``true`` on sales / a credit note is
    refused (outward RCM is a logged gap); ignored for non-GST types."""
    v = raw.get("reverse_charge")
    if v is None or etype not in ("sales", "purchase", *NOTE_TYPES):
        return None
    if not isinstance(v, bool):
        raise EntryError("reverse_charge must be true or false")
    if gd.direction(etype) == "sales":
        if v:
            raise EntryError(RCM_ON_SALES)
        return None
    return v


def parse_intent(raw: Mapping[str, Any]) -> EntryIntent:
    """Validate a raw EntryIntent body by type (contract C4). Raises
    ``EntryError``. Fields irrelevant to the type are ignored."""
    etype = _text(raw, "type")
    if etype not in ENTRY_TYPES:
        raise EntryError(f"type must be one of {', '.join(ENTRY_TYPES)}")
    fy_id = _uuid(raw, "fy_id", etype)
    date_s = _text(raw, "date")
    if date_s is None:
        raise _missing("date", etype)
    try:
        entry_date = date_t.fromisoformat(date_s)
    except ValueError as exc:
        raise EntryError("date must be an ISO date (YYYY-MM-DD)") from exc
    narration = _text(raw, "narration")
    common = dict(type=etype, fy_id=fy_id, date=entry_date,
                  narration=narration,
                  **parse_identity(raw, etype, entry_date))
    if etype in NOTE_TYPES:
        common.update(_parse_note_fields(raw, etype, entry_date))
    common["reverse_charge"] = _parse_reverse_charge(raw, etype)

    if etype in ("sales", "purchase", *NOTE_TYPES) and \
            raw.get("items") is not None:
        if raw.get("taxable_value") is not None or \
                raw.get("gst_rate") is not None:
            raise EntryError(EITHER_ITEMS)
        if raw.get("cess_rate") is not None:
            raise EntryError(CESS_PER_ITEM)
        party = _uuid(raw, "party_ledger_id", etype)
        pos = _text(raw, "place_of_supply") or "auto"
        if pos not in PLACES_OF_SUPPLY:
            raise EntryError("place_of_supply must be one of auto, intra, inter")
        if etype in NOTE_TYPES and common["note_reason"] != "return":
            raise EntryError("items are only for a note with note_reason "
                             "\"return\"; send taxable_value and gst_rate "
                             "for a price change")
        return EntryIntent(**common, party_ledger_id=party, place_of_supply=pos,
                           items=_parse_items(raw.get("items")))

    if etype in ("sales", "purchase", *NOTE_TYPES):
        party = _uuid(raw, "party_ledger_id", etype)
        taxable = _money(raw, "taxable_value", etype)
        rate = _decimal(raw, "gst_rate", etype)
        if rate not in GST_RATES:
            raise EntryError(
                "gst_rate must be one of 0, 0.25, 3, 5, 12, 18, 28, 40")
        pos = _text(raw, "place_of_supply") or "auto"
        if pos not in PLACES_OF_SUPPLY:
            raise EntryError("place_of_supply must be one of auto, intra, inter")
        try:
            cess = sd.parse_cess_rate(raw.get("cess_rate")) or ZERO
        except sd.StockInputError as exc:
            raise EntryError(str(exc)) from exc
        return EntryIntent(**common, party_ledger_id=party,
                           taxable_value=taxable, gst_rate=rate,
                           place_of_supply=pos, cess_rate=cess)

    amount = _money(raw, "amount", etype)
    cash_bank = _uuid(raw, "cash_bank_ledger_id", etype)
    if etype == "receipt":
        return EntryIntent(**common, amount=amount, cash_bank_ledger_id=cash_bank,
                           party_ledger_id=_uuid(raw, "party_ledger_id", etype))
    pay_to = _text(raw, "pay_to")
    if pay_to is None:
        raise _missing("pay_to", etype)
    if pay_to not in PAY_TO:
        raise EntryError("pay_to must be one of party, expense")
    if pay_to == "party":
        return EntryIntent(**common, amount=amount, cash_bank_ledger_id=cash_bank,
                           pay_to=pay_to,
                           party_ledger_id=_uuid(raw, "party_ledger_id", etype))
    return EntryIntent(**common, amount=amount, cash_bank_ledger_id=cash_bank,
                       pay_to=pay_to,
                       expense_ledger_id=_uuid(raw, "expense_ledger_id", etype))


# ---------------------------------------------------------------------------
# step 2 — compose
# ---------------------------------------------------------------------------
def _m(d: Decimal) -> str:
    return str(quantize_money(d))


def _line(fact: Optional[LedgerFact], name: str, role: str, *,
          debit: Decimal = ZERO, credit: Decimal = ZERO) -> dict:
    return {"ledger_id": None if fact is None else str(fact.id),
            "ledger_name": name, "role": role, "debit": _m(debit),
            "credit": _m(credit), "will_create": fact is None}


def _require_kind(facts: EntryFacts, slot: str, field_name: str,
                  allowed: tuple[str, ...]) -> LedgerFact:
    fact = facts.slots.get(slot)
    if fact is None:                       # the caller resolves ids (404) first
        raise EntryError(f"{field_name} is required")
    if fact.kind not in allowed:
        raise EntryError(
            f"{field_name} must be a {' or '.join(allowed)} ledger "
            f"({fact.name!r} is {fact.kind})")
    if slot == "party" and fact.is_control:
        raise EntryError(
            f"{field_name} must be a party ledger "
            f"({fact.name!r} is a control ledger; pick a party)")
    return fact


def _system(facts: EntryFacts, code: str) -> LedgerFact:
    fact = facts.system.get(code)
    if fact is None:
        raise LookupError(f"system ledger {code} is not seeded for this company")
    return fact


def tax_split(intent: EntryIntent, company_state: str, party_state: str) -> str:
    """``cgst_sgst`` or ``igst`` from place of supply (``auto`` compares the
    company and party state codes)."""
    if intent.place_of_supply == "intra":
        return SPLIT_CGST_SGST
    if intent.place_of_supply == "inter":
        return SPLIT_IGST
    if not company_state or not party_state:
        raise EntryError(
            "place_of_supply: the company or party state code is blank, so "
            "'auto' cannot decide — choose intra (same state) or inter "
            "(other state)")
    return SPLIT_CGST_SGST if company_state == party_state else SPLIT_IGST


def _totals(taxable: Decimal, taxes: Decimal, rcm: bool = False
            ) -> tuple:
    """(exact, invoice_total, round_off): C6 whole-rupee total of what the
    party is owed — taxable + taxes, or taxable only under reverse charge
    (E-C3: the recipient pays the tax to the government, not the supplier)."""
    exact = quantize_money(taxable + (ZERO if rcm else taxes))
    total = round_to_rupee(exact)
    return exact, total, quantize_money(total - exact)


def cess_of(taxable: Decimal, cess_rate: Optional[Decimal]) -> Decimal:
    """E-C3: ad-valorem cess = HALF_UP(taxable × cess_rate / 100) to paise."""
    if not cess_rate:
        return ZERO
    return quantize_money(taxable * cess_rate / Decimal(100))


def compute_tax(taxable: Decimal, rate: Decimal, split: str,
                rcm: bool = False, cess_rate: Decimal = ZERO) -> dict:
    """C6: the per-line HALF_UP tax (+ cess), whole-rupee total and signed
    round-off (``rcm``: the total is of the taxable value only)."""
    cgst = sgst = igst = ZERO
    if split == SPLIT_CGST_SGST:
        cgst = quantize_money(taxable * rate / Decimal(200))
        sgst = cgst
    else:
        igst = quantize_money(taxable * rate / Decimal(100))
    cess = cess_of(taxable, cess_rate)
    exact, total, ro = _totals(taxable, cgst + sgst + igst + cess, rcm)
    return {"split": split, "cgst": cgst, "sgst": sgst, "igst": igst,
            "cess": cess, "exact": exact, "round_off": ro,
            "invoice_total": total}


_HEAD_KEYS = ("cgst", "sgst", "igst", "cess")


def _sys_line(facts: EntryFacts, code: str, role: str, **side) -> dict:
    """A line on a system ledger by code; an on-demand one (E-C2) the company
    does not have yet is listed with ``will_create: true``."""
    fact = facts.system.get(code)
    if fact is not None:
        return _line(fact, fact.name, role, **side)
    spec = coa.ON_DEMAND_LEDGERS.get(code)
    if spec is None:
        raise LookupError(f"system ledger {code} is not seeded for this company")
    return _line(None, facts.system_names.get(code) or spec.name, role, **side)


def _tax_lines(intent: EntryIntent, facts: EntryFacts, tax: Mapping,
               rcm: bool) -> List[dict]:
    """The tax head lines. Forward charge: Output heads credited (sales) /
    Input heads debited (purchase), mirrored for a note. Reverse charge
    (purchase / its debit note, E-C3): each head Dr ``INPUT_*_RCM`` and Cr
    ``OUTPUT_*_RCM`` (a debit note the other way round)."""
    on_debit = intent.party_on_debit
    if not rcm:
        prefix = "OUTPUT_" if intent.direction == "sales" else "INPUT_"
        out = []
        for key in _HEAD_KEYS:
            amt = tax.get(key, ZERO)
            if amt == ZERO:
                continue
            side = {"credit": amt} if on_debit else {"debit": amt}
            out.append(_sys_line(facts, prefix + key.upper(), "tax", **side))
        return out
    ins, outs = [], []
    for key in _HEAD_KEYS:
        amt = tax.get(key, ZERO)
        if amt == ZERO:
            continue
        head = key.upper()
        in_side = {"credit": amt} if on_debit else {"debit": amt}
        out_side = {"debit": amt} if on_debit else {"credit": amt}
        ins.append(_sys_line(facts, f"INPUT_{head}_RCM", "tax", **in_side))
        outs.append(_sys_line(facts, f"OUTPUT_{head}_RCM", "tax", **out_side))
    return ins + outs


def _round_off_lines(facts: EntryFacts, ro: Decimal,
                     on_debit: bool) -> List[dict]:
    if ro == ZERO:
        return []
    fact = _system(facts, coa.CODE_ROUND_OFF)
    # Sales: +ve → Cr, -ve → Dr. Purchase: the mirror image.
    credit_side = (ro > ZERO) if on_debit else (ro < ZERO)
    side = {"credit": abs(ro)} if credit_side else {"debit": abs(ro)}
    return [_line(fact, fact.name, "round_off", **side)]


def _invoice_lines(intent: EntryIntent, facts: EntryFacts,
                   party: LedgerFact, tax: dict, rcm: bool = False
                   ) -> List[dict]:
    # ``sales`` = the party is debited (sales invoice, debit note); the tax
    # heads are Output for the sales side (sales, credit note), else Input.
    sales = intent.party_on_debit
    taxable = intent.taxable_value
    tax_lines = _tax_lines(intent, facts, tax, rcm)
    ro_lines = _round_off_lines(facts, tax["round_off"], sales)
    nominal_name = facts.nominal.name if facts.nominal else facts.nominal_name
    total = tax["invoice_total"]
    if sales:
        return ([_line(party, party.name, "party", debit=total),
                 _line(facts.nominal, nominal_name, "nominal", credit=taxable)]
                + tax_lines + ro_lines)
    return ([_line(facts.nominal, nominal_name, "nominal", debit=taxable)]
            + tax_lines + ro_lines
            + [_line(party, party.name, "party", credit=total)])


def item_rate(intent_line: ItemIntent, facts: EntryFacts) -> Decimal:
    """The GST rate of an item line: as sent, else — on a note against an
    invoice — the rate that invoice used for the item, else the item's own."""
    if intent_line.gst_rate is not None:
        return intent_line.gst_rate
    if facts.original is not None:
        on = facts.original.items.get(intent_line.stock_item_id)
        if on is not None and on.gst_rate is not None:
            return on.gst_rate
    return facts.item_facts[intent_line.stock_item_id].gst_rate


def item_cess_rate(intent_line: ItemIntent, facts: EntryFacts) -> Decimal:
    """The cess % of an item line (E-C3): as sent, else — on a note against an
    invoice — the rate that invoice used for the item, else the item's own
    (NULL → 0)."""
    if intent_line.cess_rate is not None:
        return intent_line.cess_rate
    if facts.original is not None:
        on = facts.original.items.get(intent_line.stock_item_id)
        if on is not None:
            return on.cess_rate or ZERO
    return facts.item_facts[intent_line.stock_item_id].cess_rate or ZERO


def _item_invoice(intent: EntryIntent, facts: EntryFacts, party: LedgerFact,
                  split: str, rcm: bool = False):
    """Plan 0012 S5: per line taxable = q(qty × rate), tax per line (C6), sums
    per head, one nominal per distinct GST rate (ascending), round-off on the
    total. Returns (lines, tax, items). ``sales`` = the party is debited."""
    sales = intent.party_on_debit
    intra = split == SPLIT_CGST_SGST
    calcs = [sd.item_line(x.qty, x.rate, item_rate(x, facts), intra)
             for x in intent.items]
    tot = sd.item_totals(calcs)
    cess_rates = [item_cess_rate(x, facts) for x in intent.items]
    cesses = [cess_of(c.taxable, r) for c, r in zip(calcs, cess_rates)]
    cess_total = quantize_money(sum(cesses, ZERO))
    _exact, inv_total, ro = _totals(
        tot["taxable"], tot["cgst"] + tot["sgst"] + tot["igst"] + cess_total,
        rcm)
    if inv_total > _MAX_MONEY:
        raise EntryError("items: the invoice total is too large")
    if inv_total == ZERO:
        raise EntryError("items are too small: the invoice total rounds to 0.00")
    nominal_lines = []
    for rate, taxable in tot["by_rate"]:
        if taxable == ZERO:
            continue
        fact = facts.nominals.get(rate)
        name = fact.name if fact else facts.nominal_names[rate]
        side = {"credit": taxable} if sales else {"debit": taxable}
        nominal_lines.append(_line(fact, name, "nominal", **side))
    tax = {"cgst": tot["cgst"], "sgst": tot["sgst"], "igst": tot["igst"],
           "cess": cess_total, "round_off": ro, "invoice_total": inv_total}
    tax_lines = _tax_lines(intent, facts, tax, rcm)
    ro_lines = _round_off_lines(facts, ro, sales)
    total = tax["invoice_total"]
    if sales:
        lines = ([_line(party, party.name, "party", debit=total)]
                 + nominal_lines + tax_lines + ro_lines)
    else:
        lines = (nominal_lines + tax_lines + ro_lines
                 + [_line(party, party.name, "party", credit=total)])
    items = []
    for i, (x, c, cr, ce) in enumerate(
            zip(intent.items, calcs, cess_rates, cesses), start=1):
        it = facts.item_facts[x.stock_item_id]
        items.append({"line_no": i, "stock_item_id": str(it.id),
                      "name": it.name, "unit": it.unit,
                      "qty": sd.fmt_qty(c.qty), "rate": sd.fmt_rate(c.rate),
                      "taxable_value": _m(c.taxable),
                      "gst_rate": sd.fmt_gst(c.gst_rate), "cgst": _m(c.cgst),
                      "sgst": _m(c.sgst), "igst": _m(c.igst),
                      "cess_rate": sd.fmt_gst(cr), "cess": _m(ce)})
    tax_out = {"split": split, **{k: _m(v) for k, v in tax.items()}}
    taxes = [gd.ItemTax(hsn_sac=facts.item_facts[x.stock_item_id].hsn_sac,
                        unit=facts.item_facts[x.stock_item_id].unit,
                        qty=c.qty, gst_rate=c.gst_rate, taxable=c.taxable,
                        cgst=c.cgst, sgst=c.sgst, igst=c.igst, cess=ce)
             for x, c, ce in zip(intent.items, calcs, cesses)]
    return lines, tax_out, items, taxes


def reverse_charge_of(intent: EntryIntent, facts: EntryFacts,
                      party: LedgerFact) -> bool:
    """E-C3: whether the entry is under inward reverse charge. Purchase: as
    sent, else the supplier's default. Debit note against an invoice in the
    books: always that invoice's (a different value sent → 422); one without
    an original in the books is treated as a purchase. Sales side: never."""
    if intent.direction != "purchase":
        return False
    orig = facts.original
    if intent.type == "debit_note" and orig is not None:
        if (intent.reverse_charge is not None
                and intent.reverse_charge != orig.reverse_charge):
            raise EntryError(RCM_DEBIT_NOTE)
        return orig.reverse_charge
    if intent.reverse_charge is not None:
        return intent.reverse_charge
    return bool(party.reverse_charge_default)


def party_registered(party: Optional[LedgerFact]) -> bool:
    """A Regular party with a GSTIN — the supplier whose invoice no. and date
    a posted purchase must carry (A-C3)."""
    return bool(party and party.gstin and party.registration_type == "Regular")


def gst_warnings(intent: EntryIntent, party: LedgerFact,
                 pos: Optional[str],
                 original_date: Optional[date_t] = None) -> List[str]:
    """What stops this entry being posted as a complete GST document (A-C1);
    drafts may be saved regardless. For a note: the GST time-limit warning."""
    out: List[str] = []
    if intent.is_note:
        warn = nt.time_limit_warning(original_date, intent.date)
        if warn:
            out.append(warn)
    if intent.type == "purchase" and party_registered(party):
        if not intent.party_invoice_no:
            out.append("Supplier invoice no. is required to post")
        if intent.party_invoice_date is None:
            out.append("Supplier invoice date is required to post")
    if not pos:
        out.append("Place of supply is unknown — set the customer's state")
    return out


def gst_status(intent: EntryIntent, party: LedgerFact, preview: dict) -> str:
    """``gst_detail_status`` of a freshly composed invoice entry."""
    return gd.detail_status(
        kind=intent.type, has_lines=bool(preview["gst"]["lines"]),
        place=preview["gst"]["place_of_supply"],
        party_registered=party_registered(party),
        invoice_no=intent.party_invoice_no,
        invoice_date=intent.party_invoice_date)


def _check_note(intent: EntryIntent, facts: EntryFacts) -> None:
    """The 422 rules of a credit / debit note that need the resolved facts:
    items need stock on; the date may not precede the original invoice."""
    if intent.has_items and not facts.stock_enabled:
        raise EntryError("items: stock is not enabled for this company")
    orig = facts.original
    on = (orig.invoice_date if orig is not None
          else intent.original_invoice_date)
    if on is not None and intent.date < on:
        raise EntryError(
            f"date cannot be before the original invoice date "
            f"({on.isoformat()})")


def _clamp_to_left(tax: dict, intent: EntryIntent,
                   orig: nt.OriginalFacts, rcm: bool = False) -> dict:
    """A note that credits all the taxable value left at its rate may not
    claim more tax than is left (see ``notes.clamp_final_tax``); the invoice
    total and round-off follow."""
    rem = orig.left_by_rate().get(intent.gst_rate)
    if rem is None:
        return tax
    cgst, sgst, igst, cess = nt.clamp_final_tax(
        rem, intent.taxable_value, tax["cgst"], tax["sgst"], tax["igst"],
        tax["cess"])
    if (cgst, sgst, igst, cess) == (tax["cgst"], tax["sgst"], tax["igst"],
                                    tax["cess"]):
        return tax
    exact, total, ro = _totals(intent.taxable_value,
                               cgst + sgst + igst + cess, rcm)
    return {**tax, "cgst": cgst, "sgst": sgst, "igst": igst, "cess": cess,
            "exact": exact, "round_off": ro, "invoice_total": total}


def compose(intent: EntryIntent, facts: EntryFacts) -> dict:
    """The C4 ``preview`` dict for ``intent`` given resolved ``facts``. Raises
    ``EntryError`` (→ 422) for a wrong ledger kind, a date outside the FY, or an
    undecidable ``auto`` place of supply."""
    if not (facts.fy_start <= intent.date <= facts.fy_end):
        raise EntryError(
            f"date {intent.date.isoformat()} is outside financial year "
            f"{facts.fy_label} ({facts.fy_start.isoformat()} to "
            f"{facts.fy_end.isoformat()})")

    orig = facts.original
    if intent.is_note:
        _check_note(intent, facts)
    tax_out: Optional[dict] = None
    items_out: List[dict] = []
    gst_lines: List[gd.GstLine] = []
    party: Optional[LedgerFact] = None
    rcm = False
    if intent.has_items:
        party = _require_kind(facts, "party", "party_ledger_id",
                              (_PARTY_KIND[intent.type],))
        rcm = reverse_charge_of(intent, facts, party)
        split = (orig.split if orig is not None else
                 tax_split(intent, facts.company_state_code, party.state_code))
        lines, tax_out, items_out, item_taxes = _item_invoice(
            intent, facts, party, split, rcm)
        gst_lines = gd.build_gst_lines(items=item_taxes)
        note = _NOTES_RCM[intent.type] if rcm else _NOTES[intent.type]
    elif intent.is_gst_doc:
        party = _require_kind(facts, "party", "party_ledger_id",
                              (_PARTY_KIND[intent.type],))
        rcm = reverse_charge_of(intent, facts, party)
        split = (orig.split if orig is not None else
                 tax_split(intent, facts.company_state_code, party.state_code))
        tax = compute_tax(intent.taxable_value, intent.gst_rate, split, rcm,
                          intent.cess_rate)
        if orig is not None and intent.gst_rate in orig.rates:
            tax = _clamp_to_left(tax, intent, orig, rcm)
        if tax["invoice_total"] == ZERO:
            # e.g. 0.01 at 0%: the whole-rupee total is 0, leaving a 0/0 party
            # line that can never be posted.
            raise EntryError(
                "taxable_value is too small: the invoice total rounds to 0.00")
        lines = _invoice_lines(intent, facts, party, tax, rcm)
        gst_lines = gd.build_gst_lines(
            taxable=intent.taxable_value, gst_rate=intent.gst_rate,
            cgst=tax["cgst"], sgst=tax["sgst"], igst=tax["igst"],
            cess=tax["cess"])
        tax_out = {"split": split, "cgst": _m(tax["cgst"]),
                   "sgst": _m(tax["sgst"]), "igst": _m(tax["igst"]),
                   "cess": _m(tax["cess"]),
                   "round_off": _m(tax["round_off"]),
                   "invoice_total": _m(tax["invoice_total"])}
        note = _NOTES_RCM[intent.type] if rcm else _NOTES[intent.type]
    else:
        cash_bank = _require_kind(facts, "cash_bank", "cash_bank_ledger_id",
                                  _CASH_BANK_KINDS)
        amt = intent.amount
        if intent.type == "receipt":
            party = _require_kind(facts, "party", "party_ledger_id",
                                  ("customer",))
            lines = [_line(cash_bank, cash_bank.name, "cash_bank", debit=amt),
                     _line(party, party.name, "party", credit=amt)]
            note = _NOTES["receipt"]
        elif intent.pay_to == "party":
            party = _require_kind(facts, "party", "party_ledger_id",
                                  ("supplier",))
            lines = [_line(party, party.name, "party", debit=amt),
                     _line(cash_bank, cash_bank.name, "cash_bank", credit=amt)]
            note = _NOTES["payment_party"]
        else:
            exp = _require_kind(facts, "expense", "expense_ledger_id",
                                ("expense",))
            lines = [_line(exp, exp.name, "expense", debit=amt),
                     _line(cash_bank, cash_bank.name, "cash_bank", credit=amt)]
            note = _NOTES["payment_expense"]

    gst_out: Optional[dict] = None
    warnings: List[str] = []
    if intent.is_gst_doc:
        pos = ((orig.place_of_supply if orig is not None else None)
               or gd.place_of_supply(
                   intent.type, facts.company_state_code, party.state_code,
                   intent.place_of_supply))
        gst_out = {"place_of_supply": pos,
                   "place_of_supply_name": (config.STATE_CODES.get(pos)
                                            if pos else None),
                   "party_gstin": party.gstin or None,
                   "reverse_charge": rcm,
                   "lines": [gd.line_dict(x) for x in gst_lines]}
        tax_out["reverse_charge"] = rcm
        warnings = gst_warnings(
            intent, party, pos,
            orig.invoice_date if orig is not None
            else intent.original_invoice_date)
        if (intent.type == "purchase" and party.reverse_charge_default
                and intent.reverse_charge is False):
            warnings.append(RCM_SUPPLIER_WARNING)

    total_debit = quantize_money(sum((Decimal(x["debit"]) for x in lines), ZERO))
    total_credit = quantize_money(sum((Decimal(x["credit"]) for x in lines), ZERO))
    return {"type": intent.type,
            "voucher_type_id": str(facts.voucher_type_id),
            "voucher_type_name": facts.voucher_type_name,
            "date": intent.date.isoformat(),
            "lines": lines,
            "total_debit": _m(total_debit), "total_credit": _m(total_credit),
            "balanced": total_debit == total_credit,
            "tax": tax_out,
            "note": note,
            "items": items_out,
            "gst": gst_out,
            "gst_warnings": warnings}


def default_narration(intent: EntryIntent, preview: dict) -> str:
    """``"<Type> – <party or expense name>"`` (contract C5)."""
    role = "expense" if intent.pay_to == "expense" else "party"
    name = next(x["ledger_name"] for x in preview["lines"] if x["role"] == role)
    return f"{_TYPE_NAME[intent.type]} – {name}"
