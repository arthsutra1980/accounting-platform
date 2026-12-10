"""Purchase reconciliation: our books against the portal's supplier data
(plan 0018 D, contract D-C2…D-C7). Pure: no ORM, no I/O, ``Decimal`` money.

Readers (the GSTR-2A reader now, the 2B reader in Phase F) turn a portal file
into ``PortalInvoice`` records; the service loads the period's purchases and
debit notes as ``BookDoc`` records; ``match`` pairs them deterministically and
``summary`` turns the saved results plus the user's actions into the ITC
summary that GSTR-3B can use.

Matching (D-C4), in this order, each voucher and portal document used once:
1. ``exact``      — same GSTIN, same document family, identical doc no.
                     (trimmed, upper-case);
2. ``normalised`` — same GSTIN and family, same ``normalise_invoice_no``;
3. ``suggested``  — same GSTIN and family, different no., total tax within
                     ``tolerance`` and doc dates at most ``date_window_days``
                     apart. Counts as a match only once a user accepts it.
A pair is ``matched`` when taxable and every head differ by at most
``tolerance``, else ``amount_mismatch``. Families: a portal invoice (and a
supplier's debit note) pairs with a Purchase; a portal credit note pairs with
our Debit Note (B-C2 books a supplier's credit note as a debit note).
"""
from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import (Dict, Iterable, List, Mapping, Optional, Sequence, Set,
                    Tuple)

from .gst_detail import normalise_invoice_no
from .money import ZERO, quantize_money

# --- vocabulary -------------------------------------------------------------------
HEADS = ("igst", "cgst", "sgst", "cess")
AMOUNTS = ("taxable",) + HEADS

INVOICE = "invoice"
CREDIT_NOTE = "credit_note"
DEBIT_NOTE = "debit_note"
DOC_TYPES = (INVOICE, CREDIT_NOTE, DEBIT_NOTE)

PURCHASE = "purchase"              # voucher natures on the books side
BOOK_NATURES = (PURCHASE, DEBIT_NOTE)

GSTR2A = "gstr2a"
GSTR2B = "gstr2b"
SOURCE_KINDS = (GSTR2A, GSTR2B)

MATCHED = "matched"
AMOUNT_MISMATCH = "amount_mismatch"
MISSING_IN_PORTAL = "missing_in_portal"
MISSING_IN_BOOKS = "missing_in_books"
SUGGESTED = "suggested"
OUTCOMES = (MATCHED, AMOUNT_MISMATCH, MISSING_IN_PORTAL, MISSING_IN_BOOKS,
            SUGGESTED)

EXACT = "exact"
NORMALISED = "normalised"
MATCH_KINDS = (EXACT, NORMALISED, SUGGESTED)

PERIOD_MISMATCH = "period_mismatch"
DUPLICATE_IN_PORTAL = "duplicate_in_portal"
DUPLICATE_IN_BOOKS = "duplicate_in_books"
RCM_MISMATCH = "rcm_mismatch"            # Phase E fills
ITC_NOT_AVAILABLE = "itc_not_available"  # Phase F fills
RATE_DERIVED = "rate_derived"
UNREADABLE = "unreadable"
FLAGS = (PERIOD_MISMATCH, DUPLICATE_IN_PORTAL, DUPLICATE_IN_BOOKS,
         RCM_MISMATCH, ITC_NOT_AVAILABLE, RATE_DERIVED, UNREADABLE)

ACCEPT = "accept"
REJECT = "reject"
RESOLVE = "resolve"
IGNORE = "ignore"
LINK = "link"
ACTIONS = (ACCEPT, REJECT, RESOLVE, IGNORE, LINK)
OPEN = "open"

DEFAULT_TOLERANCE = Decimal("1.00")
DEFAULT_DATE_WINDOW_DAYS = 7
MAX_TOLERANCE = Decimal("100")
MAX_DATE_WINDOW_DAYS = 31
LOOKBACK_MONTHS = 2                      # D-C3: previous 2 months


def money(value) -> Decimal:
    return quantize_money(Decimal(value))


def _zero_heads() -> Dict[str, Decimal]:
    return {h: ZERO for h in HEADS}


# --- config ---------------------------------------------------------------------------
class ConfigError(ValueError):
    """A bad matching option (→ 422; the message is user-facing)."""


@dataclass(frozen=True)
class Config:
    tolerance: Decimal = DEFAULT_TOLERANCE
    date_window_days: int = DEFAULT_DATE_WINDOW_DAYS

    def as_dict(self) -> dict:
        return {"tolerance": format(self.tolerance, "f"),
                "date_window_days": self.date_window_days}


def parse_config(tolerance: Optional[str] = None,
                 date_window_days: Optional[str] = None) -> Config:
    """D-C4: ``tolerance`` 0–100 (rupees per head), ``date_window_days``
    0–31; blank → the defaults."""
    tol = DEFAULT_TOLERANCE
    if tolerance is not None and str(tolerance).strip():
        try:
            tol = Decimal(str(tolerance).strip())
        except InvalidOperation as exc:
            raise ConfigError("tolerance must be a number from 0 to 100") \
                from exc
        if not tol.is_finite() or tol < 0 or tol > MAX_TOLERANCE:
            raise ConfigError("tolerance must be a number from 0 to 100")
        tol = money(tol)
    window = DEFAULT_DATE_WINDOW_DAYS
    if date_window_days is not None and str(date_window_days).strip():
        raw = str(date_window_days).strip()
        if not raw.isdigit() or int(raw) > MAX_DATE_WINDOW_DAYS:
            raise ConfigError("date_window_days must be a whole number "
                              "from 0 to 31")
        window = int(raw)
    return Config(tolerance=tol, date_window_days=window)


# --- inputs (D-C2, D-C3) ---------------------------------------------------------------
@dataclass(frozen=True)
class Line:
    """One per-rate line: taxable + tax heads, stored positive."""
    rate: Optional[Decimal]
    taxable: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO

    def as_dict(self) -> dict:
        return {"rate": self.rate, "taxable": self.taxable, "igst": self.igst,
                "cgst": self.cgst, "sgst": self.sgst, "cess": self.cess}

    @classmethod
    def from_dict(cls, d: Mapping) -> "Line":
        rate = d.get("rate")
        return cls(rate=Decimal(str(rate)) if rate not in (None, "") else None,
                   **{k: money(str(d.get(k) or "0")) for k in AMOUNTS})


def totals(lines: Iterable[Line]) -> Dict[str, Decimal]:
    out = {k: ZERO for k in AMOUNTS}
    for ln in lines:
        for k in AMOUNTS:
            out[k] = money(out[k] + getattr(ln, k))
    return out


def total_tax(lines: Iterable[Line]) -> Decimal:
    t = totals(lines)
    return money(sum((t[h] for h in HEADS), ZERO))


@dataclass(frozen=True)
class PortalInvoice:
    """One portal document (D-C1 ``gst_recon_portal_rows``). Lines are
    positive; ``doc_type`` says whether it adds or reduces ITC."""
    row_no: int
    doc_type: str
    supplier_gstin: str
    doc_no: str
    doc_date: Optional[date] = None
    supplier_name: Optional[str] = None
    sheet: Optional[str] = None
    doc_value: Optional[Decimal] = None
    place_of_supply: Optional[str] = None
    reverse_charge: bool = False
    lines: Tuple[Line, ...] = ()
    itc_available: Optional[bool] = None
    itc_reason: Optional[str] = None
    filing_period: Optional[str] = None
    filing_date: Optional[date] = None
    flags: Tuple[str, ...] = ()
    id: Optional[uuid.UUID] = None          # set once saved

    @property
    def doc_no_norm(self) -> str:
        return normalise_invoice_no(self.doc_no)

    @property
    def sign(self) -> int:
        return -1 if self.doc_type == CREDIT_NOTE else 1


@dataclass(frozen=True)
class BookDoc:
    """A posted Purchase / Debit Note voucher in the run's scope."""
    voucher_id: uuid.UUID
    nature: str
    date: date
    gstin: str
    invoice_no: Optional[str] = None       # party_invoice_no
    number: Optional[str] = None
    party_name: Optional[str] = None
    lines: Tuple[Line, ...] = ()
    reverse_charge: bool = False            # plan 0018 E-C7

    @property
    def doc_no_norm(self) -> str:
        return normalise_invoice_no(self.invoice_no)

    @property
    def sign(self) -> int:
        return -1 if self.nature == DEBIT_NOTE else 1


def _portal_family(p: PortalInvoice) -> str:
    return DEBIT_NOTE if p.doc_type == CREDIT_NOTE else PURCHASE


def _book_family(b: BookDoc) -> str:
    return DEBIT_NOTE if b.nature == DEBIT_NOTE else PURCHASE


def _exact(no: Optional[str]) -> str:
    return (no or "").strip().upper()


# --- books scope (D-C3) ----------------------------------------------------------------
def months_back(d: date, n: int) -> date:
    """The first day of the month ``n`` months before ``d``'s month."""
    y, m = d.year, d.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def scope_start(period_from: date) -> date:
    return months_back(period_from, LOOKBACK_MONTHS)


def select_books(candidates: Iterable[BookDoc], *, period_from: date,
                 period_to: date,
                 matched_before: Set[uuid.UUID]) -> List[BookDoc]:
    """Vouchers dated in the period, plus those of the previous 2 months not
    already matched in an earlier ready run (late uploads by suppliers).
    Vouchers without a GSTIN are skipped (nothing to match on)."""
    start = scope_start(period_from)
    out = []
    for b in candidates:
        if not b.gstin or b.nature not in BOOK_NATURES:
            continue
        if period_from <= b.date <= period_to:
            out.append(b)
        elif start <= b.date < period_from and b.voucher_id not in \
                matched_before:
            out.append(b)
    return sorted(out, key=_book_order)


def _book_order(b: BookDoc):
    return (b.date, b.number or "", str(b.voucher_id))


# --- matching (D-C4, D-C5) -------------------------------------------------------------
@dataclass(frozen=True)
class Result:
    outcome: str
    portal: Optional[PortalInvoice] = None
    book: Optional[BookDoc] = None
    match_kind: Optional[str] = None
    diffs: Mapping[str, Decimal] = field(default_factory=dict)
    flags: Tuple[str, ...] = ()
    id: Optional[uuid.UUID] = None          # set once saved


def diffs(book: BookDoc, portal: PortalInvoice) -> Dict[str, Decimal]:
    """Per amount ``book − portal`` (both positive amounts)."""
    b, p = totals(book.lines), totals(portal.lines)
    return {k: money(b[k] - p[k]) for k in AMOUNTS}


def _equal(d: Mapping[str, Decimal], tolerance: Decimal) -> bool:
    return all(abs(d[k]) <= tolerance for k in AMOUNTS)


def _ordered_flags(flags: Iterable[str]) -> Tuple[str, ...]:
    s = set(flags)
    return tuple(f for f in FLAGS if f in s) + tuple(sorted(s - set(FLAGS)))


def match(portal_docs: Sequence[PortalInvoice], books: Sequence[BookDoc],
          config: Config = Config()) -> List[Result]:
    """Pair portal documents with book vouchers (D-C4) and classify each
    pairing or orphan (D-C5). Deterministic: portal documents in row order,
    books in (date, number, id) order; ties go to the first."""
    portal = sorted(portal_docs, key=lambda p: p.row_no)
    book_list = sorted(books, key=_book_order)

    p_keys = Counter((p.supplier_gstin, _portal_family(p), p.doc_no_norm)
                     for p in portal if p.doc_no_norm)
    b_keys = Counter((b.gstin, _book_family(b), b.doc_no_norm)
                     for b in book_list if b.doc_no_norm)

    def p_flags(p: PortalInvoice) -> Set[str]:
        f = set(p.flags)
        if p_keys[(p.supplier_gstin, _portal_family(p), p.doc_no_norm)] > 1:
            f.add(DUPLICATE_IN_PORTAL)
        return f

    def b_flags(b: BookDoc) -> Set[str]:
        if b.doc_no_norm and b_keys[(b.gstin, _book_family(b),
                                     b.doc_no_norm)] > 1:
            return {DUPLICATE_IN_BOOKS}
        return set()

    pairs: Dict[int, Tuple[BookDoc, str]] = {}      # portal index → book, kind
    used: Set[uuid.UUID] = set()

    def same_party(p: PortalInvoice, b: BookDoc) -> bool:
        return (b.voucher_id not in used and b.gstin == p.supplier_gstin
                and _book_family(b) == _portal_family(p))

    for kind, key in ((EXACT, _exact), (NORMALISED, normalise_invoice_no)):
        for i, p in enumerate(portal):
            if i in pairs or not key(p.doc_no):
                continue
            for b in book_list:
                if same_party(p, b) and key(b.invoice_no) == key(p.doc_no):
                    pairs[i] = (b, kind)
                    used.add(b.voucher_id)
                    break

    tol, window = config.tolerance, config.date_window_days
    for i, p in enumerate(portal):
        if i in pairs or p.doc_date is None:
            continue
        p_tax = total_tax(p.lines)
        best = None
        for n, b in enumerate(book_list):
            if not same_party(p, b) or (
                    b.doc_no_norm and b.doc_no_norm == p.doc_no_norm):
                continue
            tax_gap = abs(total_tax(b.lines) - p_tax)
            days = abs((b.date - p.doc_date).days)
            if tax_gap <= tol and days <= window:
                rank = (tax_gap, days, n)
                if best is None or rank < best[0]:
                    best = (rank, b)
        if best is not None:
            pairs[i] = (best[1], SUGGESTED)
            used.add(best[1].voucher_id)

    results: List[Result] = []
    for i, p in enumerate(portal):
        if i not in pairs:
            results.append(Result(outcome=MISSING_IN_BOOKS, portal=p,
                                  flags=_ordered_flags(p_flags(p))))
            continue
        b, kind = pairs[i]
        d = diffs(b, p)
        flags = p_flags(p) | b_flags(b)
        if p.doc_date is not None and (p.doc_date.year, p.doc_date.month) \
                != (b.date.year, b.date.month):
            flags.add(PERIOD_MISMATCH)
        if bool(p.reverse_charge) != bool(b.reverse_charge):
            flags.add(RCM_MISMATCH)            # E-C7; outcomes unchanged
        if kind == SUGGESTED:
            outcome = SUGGESTED
        else:
            outcome = MATCHED if _equal(d, tol) else AMOUNT_MISMATCH
        results.append(Result(outcome=outcome, portal=p, book=b,
                              match_kind=kind, diffs=d,
                              flags=_ordered_flags(flags)))
    for b in book_list:
        if b.voucher_id not in used:
            results.append(Result(outcome=MISSING_IN_PORTAL, book=b,
                                  flags=_ordered_flags(b_flags(b))))
    return results


def counts(results: Sequence[Result],
           portal_docs: Sequence[PortalInvoice]) -> Dict[str, int]:
    """Run counts: per outcome, ``unreadable`` portal documents, ``total``."""
    c = {o: 0 for o in OUTCOMES}
    for r in results:
        c[r.outcome] += 1
    c["unreadable"] = sum(1 for p in portal_docs if UNREADABLE in p.flags)
    c["total"] = len(results)
    return c


# --- actions (D-C6) ------------------------------------------------------------------
class ActionRefused(Exception):
    """The action does not fit the result (→ 409; message user-facing)."""


class ActionInvalid(ValueError):
    """The request is incomplete (→ 422; message user-facing)."""


_LABEL = {MATCHED: "a matched result", AMOUNT_MISMATCH: "an amount mismatch",
          MISSING_IN_PORTAL: "a voucher not in the portal",
          MISSING_IN_BOOKS: "a portal document not in the books",
          SUGGESTED: "a suggested match"}


def check_action(outcome: str, action: str, *, note: Optional[str],
                 voucher_id: Optional[uuid.UUID]) -> None:
    """D-C6 rules: ``accept`` / ``reject`` only on ``suggested``; ``link`` on
    a portal document not in the books (with the book voucher to pair it
    with); ``resolve`` / ``ignore`` with a note on any non-matched outcome."""
    if action not in ACTIONS:
        raise ActionInvalid(f"action must be one of {', '.join(ACTIONS)}")
    if action in (ACCEPT, REJECT):
        if outcome != SUGGESTED:
            raise ActionRefused(f"Only a suggested match can be {action}ed; "
                                f"this is {_LABEL[outcome]}")
    elif action == LINK:
        if outcome == MISSING_IN_PORTAL:
            raise ActionRefused(
                "Link this voucher from its portal document (In portal, not "
                "in books) by choosing the voucher there")
        if outcome != MISSING_IN_BOOKS:
            raise ActionRefused(f"Only an unmatched document can be linked; "
                                f"this is {_LABEL[outcome]}")
        if voucher_id is None:
            raise ActionInvalid("voucher_id is required to link")
    else:
        if outcome == MATCHED:
            raise ActionRefused(f"A matched result cannot be {action}d")
        if not (note or "").strip():
            raise ActionInvalid(f"A note is required to {action}")


def link_refusal(portal: PortalInvoice, book: BookDoc,
                 taken: Set[uuid.UUID]) -> Optional[str]:
    """Why ``book`` cannot be linked to ``portal`` (None = it can)."""
    if book.gstin != portal.supplier_gstin:
        return (f"The voucher's supplier GSTIN ({book.gstin or 'none'}) is "
                f"not {portal.supplier_gstin}")
    if _book_family(book) != _portal_family(portal):
        return ("A portal credit note links only to a debit note, and an "
                "invoice only to a purchase")
    if book.voucher_id in taken:
        return "This voucher is already matched in this run"
    return None


@dataclass(frozen=True)
class SavedAction:
    result_id: uuid.UUID
    action: str
    voucher_id: Optional[uuid.UUID] = None


def current_states(actions: Sequence[SavedAction]
                   ) -> Dict[uuid.UUID, SavedAction]:
    """A result's current state = its latest action (``actions`` in the order
    they were recorded)."""
    out: Dict[uuid.UUID, SavedAction] = {}
    for a in actions:
        out[a.result_id] = a
    return out


def taken_vouchers(results: Sequence[Result],
                   states: Mapping[uuid.UUID, SavedAction]) -> Set[uuid.UUID]:
    """Vouchers already paired in the run: matched / amount-mismatch pairs,
    suggestions not rejected, and vouchers linked by a current ``link``."""
    out: Set[uuid.UUID] = set()
    for r in results:
        st = states.get(r.id)
        if r.book is not None and r.portal is not None:
            if r.outcome != SUGGESTED or st is None or st.action != REJECT:
                out.add(r.book.voucher_id)
        if st is not None and st.action == LINK and st.voucher_id:
            out.add(st.voucher_id)
    return out


# --- ITC summary (D-C7) ----------------------------------------------------------------
def _signed(lines: Iterable[Line], sign: int) -> Dict[str, Decimal]:
    t = totals(lines)
    return {h: money(sign * t[h]) for h in HEADS}


def _add(into: Dict[str, Decimal], amt: Mapping[str, Decimal]) -> None:
    for h in HEADS:
        into[h] = money(into[h] + amt[h])


def _lower(book: BookDoc, portal: PortalInvoice) -> Dict[str, Decimal]:
    """The lower of the book's and the portal's (signed) tax per head."""
    b, p = _signed(book.lines, book.sign), _signed(portal.lines, portal.sign)
    return {h: min(b[h], p[h]) for h in HEADS}


def summary(results: Sequence[Result],
            states: Mapping[uuid.UUID, SavedAction],
            linked: Mapping[uuid.UUID, BookDoc], *,
            forward_only: bool = False) -> Dict[str, Dict]:
    """D-C7, per head IGST/CGST/SGST/cess (debit / credit notes negative):

    * ``itc_books`` — every book voucher in the run; ``itc_portal`` — every
      portal document;
    * ``eligible`` — matched pairs, accepted suggestions and linked documents,
      each at the lower of book and portal tax per head (Phase F will also
      require ``itc_available``);
    * ``at_risk`` — vouchers not in the portal (incl. the book side of
      suggestions not accepted), less vouchers a link has paired;
    * ``mismatch`` — |book − portal| on amount mismatches;
    * ``not_in_books`` — portal documents not in the books (incl. the portal
      side of suggestions not accepted), less linked ones.

    ``linked`` maps a result id with a current ``link`` to the linked voucher.

    ``forward_only`` (plan 0018 E-C7, for 3B 4A(5)): book vouchers under
    reverse charge are left out — their ITC is 4A(3), from the books.
    """
    out = {k: _zero_heads() for k in ("itc_books", "itc_portal", "eligible",
                                      "at_risk", "mismatch", "not_in_books")}
    linked_ids = {b.voucher_id for rid, b in linked.items()
                  if (st := states.get(rid)) is not None and st.action == LINK}
    for r in results:
        st = states.get(r.id)
        action = st.action if st is not None else OPEN
        if forward_only and (
                (r.book is not None and r.book.reverse_charge)
                or (r.outcome == MISSING_IN_BOOKS and action == LINK
                    and (lb := linked.get(r.id)) is not None
                    and lb.reverse_charge)):
            continue
        if r.book is not None:
            _add(out["itc_books"], _signed(r.book.lines, r.book.sign))
        if r.portal is not None:
            _add(out["itc_portal"], _signed(r.portal.lines, r.portal.sign))
        if r.outcome == MATCHED:
            _add(out["eligible"], _lower(r.book, r.portal))
        elif r.outcome == AMOUNT_MISMATCH:
            b = _signed(r.book.lines, r.book.sign)
            p = _signed(r.portal.lines, r.portal.sign)
            _add(out["mismatch"], {h: abs(b[h] - p[h]) for h in HEADS})
        elif r.outcome == SUGGESTED:
            if action == ACCEPT:
                _add(out["eligible"], _lower(r.book, r.portal))
            else:
                _add(out["at_risk"], _signed(r.book.lines, r.book.sign))
                _add(out["not_in_books"],
                     _signed(r.portal.lines, r.portal.sign))
        elif r.outcome == MISSING_IN_BOOKS:
            book = linked.get(r.id) if action == LINK else None
            if book is not None:
                _add(out["eligible"], _lower(book, r.portal))
            else:
                _add(out["not_in_books"],
                     _signed(r.portal.lines, r.portal.sign))
        elif r.outcome == MISSING_IN_PORTAL:
            if r.book.voucher_id not in linked_ids:
                _add(out["at_risk"], _signed(r.book.lines, r.book.sign))
    return out


def effective_state(r: Result, states: Mapping[uuid.UUID, SavedAction],
                    linked_ids: Set[uuid.UUID]) -> str:
    """The state shown for a result: its latest action, or ``link`` for a
    voucher that another result's current link has paired, else ``open``."""
    st = states.get(r.id)
    if st is not None:
        return st.action
    if r.outcome == MISSING_IN_PORTAL and r.book is not None \
            and r.book.voucher_id in linked_ids:
        return LINK
    return OPEN
