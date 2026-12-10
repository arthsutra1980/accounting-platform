"""GST returns from our own books: periods, voucher selection, GSTR-1 sections,
the GSTR-3B summary with the legal ITC set-off, the input/output tax registers
and the exceptions list (plan 0018 C2, contract C-C2…C-C7, ADR-0033/0039).

Pure (P3): no ORM, no I/O. The service loads the period's vouchers into
``GstVoucher`` rows and calls these functions; every money figure is a
``Decimal`` at 2 dp (ADR-0021), amounts come only from the stored
``voucher_gst_lines`` (never recomputed). Results are plain dicts of
``Decimal`` / ``date`` / ``str`` values; the API turns them into JSON.

Readings of the frozen contract are noted where the code applies them (and in
the plan's Log).
"""
from __future__ import annotations

import calendar
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.domain.money import ZERO, quantize_money

# --- constants ---------------------------------------------------------------
#: GSTR-1 B2CL: an unregistered inter-state invoice ABOVE this value is reported
#: invoice-wise (₹1,00,000 since 1 Aug 2024); at or below it goes to B2CS.
B2CL_THRESHOLD = Decimal("100000.00")

MONTHLY = "monthly"
QUARTERLY = "quarterly"
FREQUENCIES = (MONTHLY, QUARTERLY)

SALES = "sales"
PURCHASE = "purchase"
CREDIT_NOTE = "credit_note"
DEBIT_NOTE = "debit_note"
OUTWARD = (SALES, CREDIT_NOTE)
INWARD = (PURCHASE, DEBIT_NOTE)
GST_NATURES = OUTWARD + INWARD
NOTES = (CREDIT_NOTE, DEBIT_NOTE)

REGULAR = "Regular"

HEADS = ("igst", "cgst", "sgst", "cess")
MONEY_KEYS = ("taxable",) + HEADS

DOC_NATURE = {SALES: "Invoices for outward supply", CREDIT_NOTE: "Credit note"}

# exceptions (C-C7)
NO_GST_LINES = "no_gst_lines"
INCOMPLETE = "incomplete_gst_detail"
PURCHASE_WITHOUT_INVOICE_NO = "purchase_without_invoice_no"
REGISTERED_WITHOUT_GSTIN = "registered_party_without_gstin"
REVERSED_LATER = "reversed_later"
MISSING_HSN = "missing_hsn"
# plan 0018 E-C7: a purchase / debit note from a supplier who is usually under
# reverse charge, booked under forward charge (also every OCR draft of one,
# E-C6 — the bridge does not compose RCM)
RCM_SUPPLIER_FORWARD = "rcm_supplier_forward_charge"
INCLUDED = "included"
EXCLUDED = "excluded"

EXEMP_ROWS = (
    (True, True, "Inter-State supplies to registered persons"),
    (False, True, "Intra-State supplies to registered persons"),
    (True, False, "Inter-State supplies to unregistered persons"),
    (False, False, "Intra-State supplies to unregistered persons"),
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")


class PeriodError(ValueError):
    """A period key that is not ``YYYY-MM`` or ``YYYY-YY-Q<n>`` (→ 422)."""


def money(value) -> Decimal:
    return quantize_money(value if value is not None else ZERO)


def _zero() -> Dict[str, Decimal]:
    return {k: ZERO for k in MONEY_KEYS}


# --- periods (C-C2) ----------------------------------------------------------
@dataclass(frozen=True)
class Period:
    key: str
    label: str
    start: date
    end: date

    def contains(self, day: Optional[date]) -> bool:
        return day is not None and self.start <= day <= self.end

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "from": self.start,
                "to": self.end}


_MONTH_KEY = re.compile(r"(\d{4})-(\d{2})", re.ASCII)
_QUARTER_KEY = re.compile(r"(\d{4})-(\d{2})-Q([1-4])", re.ASCII)
_FY_LABEL = re.compile(r"(?:FY\s*)?(\d{4})-(\d{2})", re.ASCII)


def month_period(year: int, month: int) -> Period:
    last = calendar.monthrange(year, month)[1]
    return Period(key=f"{year:04d}-{month:02d}",
                  label=f"{calendar.month_name[month]} {year}",
                  start=date(year, month, 1), end=date(year, month, last))


def quarter_period(fy_start_year: int, q: int) -> Period:
    """Q1 Apr–Jun, Q2 Jul–Sep, Q3 Oct–Dec of ``fy_start_year``; Q4 Jan–Mar of
    the next calendar year."""
    first = 4 + 3 * (q - 1)
    year = fy_start_year + (1 if first > 12 else 0)
    first = (first - 1) % 12 + 1
    last_month = first + 2
    end = date(year, last_month, calendar.monthrange(year, last_month)[1])
    fy = f"{fy_start_year:04d}-{(fy_start_year + 1) % 100:02d}"
    return Period(key=f"{fy}-Q{q}",
                  label=f"Q{q} ({_MONTHS[first - 1]}–{_MONTHS[last_month - 1]}"
                        f" {year})",
                  start=date(year, first, 1), end=end)


def parse_period(key: Optional[str]) -> Period:
    """``2026-05`` (a calendar month) or ``2026-27-Q1`` (a QRMP quarter of
    FY 2026-27). Either form is accepted whatever the company's frequency."""
    text = (key or "").strip()
    m = _QUARTER_KEY.fullmatch(text)
    if m:
        start_year, yy, q = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if (start_year + 1) % 100 != yy:
            raise PeriodError(f"period {text!r} is not a valid quarter key")
        return quarter_period(start_year, q)
    m = _MONTH_KEY.fullmatch(text)
    if m and 1 <= int(m.group(2)) <= 12 and int(m.group(1)) >= 1:
        return month_period(int(m.group(1)), int(m.group(2)))
    raise PeriodError(
        "period must be a month like 2026-05 or a quarter like 2026-27-Q1")


def fy_start_year(label: str, start: date) -> int:
    """The calendar year an FY label (``FY 2026-27``) starts in; falls back to
    the FY's start date."""
    m = _FY_LABEL.fullmatch((label or "").strip())
    return int(m.group(1)) if m else start.year


def periods_for_fy(*, start: date, end: date, label: str,
                   frequency: str) -> List[Period]:
    """Months of the FY, or its four quarters, in order."""
    if frequency == QUARTERLY:
        y = fy_start_year(label, start)
        return [quarter_period(y, q) for q in (1, 2, 3, 4)]
    out: List[Period] = []
    y, mth = start.year, start.month
    while date(y, mth, 1) <= end:
        out.append(month_period(y, mth))
        y, mth = (y + 1, 1) if mth == 12 else (y, mth + 1)
    return out


# --- inputs --------------------------------------------------------------------
@dataclass(frozen=True)
class Line:
    """One stored ``voucher_gst_lines`` row."""
    gst_rate: Decimal
    taxable: Decimal
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    hsn: Optional[str] = None
    qty: Optional[Decimal] = None
    uqc: Optional[str] = None


@dataclass(frozen=True)
class Original:
    """The invoice a note is against (may lie outside the period)."""
    id: uuid.UUID
    party_gstin: Optional[str]
    place_of_supply: Optional[str]
    invoice_value: Decimal
    has_igst: bool


@dataclass(frozen=True)
class GstVoucher:
    """A Sales / Purchase / Credit Note / Debit Note voucher dated in the
    period, as the service loaded it. ``is_correction`` marks cancel contras and
    reversal vouchers (never GST documents); ``reversal_date`` is the date of
    the voucher that reversed this one."""
    id: uuid.UUID
    nature: str
    number: Optional[str]
    date: date
    status: str
    voucher_type_id: Optional[uuid.UUID] = None
    is_correction: bool = False
    reversal_date: Optional[date] = None
    party_ledger_id: Optional[uuid.UUID] = None
    party_name: Optional[str] = None
    party_registration_type: Optional[str] = None
    party_state_code: Optional[str] = None
    party_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None
    gst_detail_status: Optional[str] = None
    party_invoice_no: Optional[str] = None
    party_invoice_date: Optional[date] = None
    external_invoice_no: Optional[str] = None
    original_invoice_no: Optional[str] = None
    original_invoice_date: Optional[date] = None
    original: Optional[Original] = None
    invoice_value: Optional[Decimal] = None
    lines: Tuple[Line, ...] = ()
    # (hsn, rate) → stock item names on the voucher, for the HSN description
    item_names: Mapping[Tuple[Optional[str], Decimal], Tuple[str, ...]] = \
        field(default_factory=dict)
    # plan 0018 E: inward reverse charge, and the supplier's RCM default
    reverse_charge: bool = False
    party_reverse_charge_default: bool = False

    @property
    def doc_no(self) -> Optional[str]:
        """C-C3: sales → external no. else ours; note → ours; purchase → the
        supplier's invoice no."""
        if self.nature == SALES:
            return self.external_invoice_no or self.number
        if self.nature == PURCHASE:
            return self.party_invoice_no
        return self.number

    @property
    def value(self) -> Decimal:
        """Invoice / note value: the party ledger amount when known, else the
        sum of the GST lines."""
        if self.invoice_value is not None:
            return money(self.invoice_value)
        return money(sum((ln.taxable + ln.igst + ln.cgst + ln.sgst + ln.cess
                          for ln in self.lines), ZERO))


# --- selection (C-C3) ----------------------------------------------------------
@dataclass(frozen=True)
class Exception_:
    voucher: GstVoucher
    kind: str
    message: str
    treatment: str


@dataclass(frozen=True)
class Selection:
    period: Period
    included: List[GstVoucher]
    exceptions: List[Exception_]
    documents: List[GstVoucher]       # every numbered voucher, for docs
    cancelled_ids: frozenset          # docs: numbers that are not live docs


def _is_live(v: GstVoucher) -> bool:
    return v.status in ("posted", "reversed") and not v.is_correction


def select(vouchers: Iterable[GstVoucher], period: Period) -> Selection:
    """Which vouchers count for ``period`` (contract C-C3).

    Posted (not cancelled, not a cancel contra / reversal voucher) and dated in
    the period. A reversed original is dropped when its reversal falls in the
    same period, else kept and flagged ``reversed_later``. No GST lines →
    excluded (``no_gst_lines``); ``incomplete`` with lines → included.
    """
    included: List[GstVoucher] = []
    exc: List[Exception_] = []
    docs: List[GstVoucher] = []
    cancelled = set()
    for v in sorted(vouchers, key=_order):
        if v.nature not in GST_NATURES or not period.contains(v.date):
            continue
        if v.status == "draft":
            continue
        if v.number:
            docs.append(v)
        if not _is_live(v):
            cancelled.add(v.id)
            continue
        if v.reversal_date is not None and period.contains(v.reversal_date):
            cancelled.add(v.id)             # void within the period
            continue
        treatment = INCLUDED if v.lines else EXCLUDED
        if v.lines:
            included.append(v)
        exc.extend(_exceptions_for(v, treatment))
    return Selection(period=period, included=included, exceptions=exc,
                     documents=docs, cancelled_ids=frozenset(cancelled))


def _order(v: GstVoucher):
    return (v.date, _number_key(v.number), str(v.id))


def _number_key(number: Optional[str]):
    """Sort ``S0009`` before ``S0010`` (trailing digits numerically)."""
    text = number or ""
    m = re.search(r"(\d+)$", text)
    return (text[:m.start()] if m else text, int(m.group(1)) if m else -1, text)


def _label(v: GstVoucher) -> str:
    return v.number or "a draft"


def _exceptions_for(v: GstVoucher, treatment: str) -> List[Exception_]:
    out: List[Exception_] = []
    if not v.lines:
        out.append(Exception_(
            v, NO_GST_LINES,
            f"{_label(v)} has no GST detail lines, so it is left out of the "
            f"GST returns and registers", EXCLUDED))
    elif v.gst_detail_status == "incomplete":
        out.append(Exception_(
            v, INCOMPLETE,
            f"{_label(v)} has incomplete GST details; it is included as "
            f"stored — check its place of supply, GSTIN and invoice no.",
            INCLUDED))
    if v.nature == PURCHASE and not (v.party_invoice_no or "").strip():
        out.append(Exception_(
            v, PURCHASE_WITHOUT_INVOICE_NO,
            f"{_label(v)} has no supplier invoice no.", treatment))
    if v.party_registration_type == REGULAR and not v.party_gstin:
        out.append(Exception_(
            v, REGISTERED_WITHOUT_GSTIN,
            f"{v.party_name or 'The party'} on {_label(v)} is a Regular "
            f"(registered) party but has no GSTIN; it is treated as "
            f"unregistered", treatment))
    if v.reversal_date is not None:
        out.append(Exception_(
            v, REVERSED_LATER,
            f"{_label(v)} was reversed in a later period "
            f"({v.reversal_date.isoformat()}) — use a credit/debit note for "
            f"GST", treatment))
    if (v.nature in INWARD and v.party_reverse_charge_default
            and not v.reverse_charge):
        out.append(Exception_(
            v, RCM_SUPPLIER_FORWARD,
            f"{v.party_name or 'The supplier'} on {_label(v)} is usually "
            f"under reverse charge, but {_label(v)} is booked under forward "
            f"charge — if this supply is under reverse charge, cancel it and "
            f"re-enter it with Reverse charge ticked",
            treatment))
    if v.nature in OUTWARD and any(not ln.hsn for ln in v.lines):
        out.append(Exception_(
            v, MISSING_HSN,
            f"{_label(v)} has a GST line without an HSN/SAC code; it is "
            f"grouped under a blank HSN", treatment))
    return out


def exceptions_list(sel: Selection) -> List[dict]:
    return [{"voucher_id": e.voucher.id, "number": e.voucher.number,
             "type": e.voucher.nature, "date": e.voucher.date, "kind": e.kind,
             "message": e.message, "treatment": e.treatment}
            for e in sel.exceptions]


# --- classification helpers ------------------------------------------------------
def is_inter_state(*, place_of_supply: Optional[str], company_state: str,
                   has_igst: bool) -> bool:
    """Inter-state when the place of supply differs from the company's state;
    with either unknown, when IGST was charged."""
    if place_of_supply and company_state:
        return place_of_supply != company_state
    return has_igst


def _has_igst(v: GstVoucher) -> bool:
    return any(ln.igst for ln in v.lines)


def outward_inter(v: GstVoucher, company_state: str) -> bool:
    return is_inter_state(place_of_supply=v.place_of_supply,
                          company_state=company_state, has_igst=_has_igst(v))


def inward_inter(v: GstVoucher, company_state: str) -> bool:
    """A purchase's place of supply is our own state (A-C reading 1), so the
    supply type comes from the supplier's state (GSTIN prefix, else the party's
    state code); unknown → whether IGST was charged."""
    supplier = (v.party_gstin or "")[:2] or (v.party_state_code or "")
    return is_inter_state(place_of_supply=supplier or None,
                          company_state=company_state, has_igst=_has_igst(v))


def is_b2cl_invoice(*, party_gstin: Optional[str], inter: bool,
                    invoice_value: Decimal) -> bool:
    return (not party_gstin and inter
            and money(invoice_value) > B2CL_THRESHOLD)


def _original_is_b2cl(v: GstVoucher, company_state: str) -> bool:
    o = v.original
    if o is None:          # typed original: its value is unknown → B2CS
        return False
    inter = is_inter_state(place_of_supply=o.place_of_supply,
                           company_state=company_state, has_igst=o.has_igst)
    return is_b2cl_invoice(party_gstin=o.party_gstin, inter=inter,
                           invoice_value=o.invoice_value)


def _rate_groups(lines: Sequence[Line]) -> List[Tuple[Decimal, Dict]]:
    """Lines of one voucher summed per GST rate, in rate order."""
    acc: Dict[Decimal, Dict[str, Decimal]] = {}
    for ln in lines:
        r = Decimal(ln.gst_rate).normalize()
        t = acc.setdefault(r, _zero())
        t["taxable"] += ln.taxable
        for h in HEADS:
            t[h] += getattr(ln, h)
    return [(r, {k: money(x) for k, x in acc[r].items()})
            for r in sorted(acc)]


def _add(into: Dict[str, Decimal], amounts: Mapping[str, Decimal],
         sign: int = 1) -> None:
    for k in MONEY_KEYS:
        into[k] = money(into.get(k, ZERO) + sign * amounts.get(k, ZERO))


# --- GSTR-1 (C-C4) ---------------------------------------------------------------
def gstr1(sel: Selection, *, company_state: str) -> dict:
    """GSTR-1 sections from the period's sales and credit notes.

    Readings: 0% lines go only to ``exemp`` (and the HSN summary), not to
    b2b/b2cl/b2cs/cdnr/cdnur; a credit note to an unregistered customer goes
    to ``cdnur`` only when its linked original was B2CL, otherwise (incl. a
    typed original) it reduces the matching b2cs row.
    """
    b2b, b2cl, cdnr, cdnur = [], [], [], []
    b2cs: Dict[Tuple[str, Decimal], Dict] = {}
    exemp = {(inter, reg): ZERO for inter, reg, _ in EXEMP_ROWS}
    hsn = {True: {}, False: {}}

    for v in sel.included:
        if v.nature not in OUTWARD:
            continue
        registered = bool(v.party_gstin)
        inter = outward_inter(v, company_state)
        sign = 1 if v.nature == SALES else -1
        _hsn_add(hsn[registered], v, sign)
        for rate, amt in _rate_groups(v.lines):
            if rate == 0:
                exemp[(inter, registered)] = money(
                    exemp[(inter, registered)] + sign * amt["taxable"])
                continue
            if v.nature == SALES:
                row = _invoice_row(v, rate, amt)
                if registered:
                    b2b.append({"gstin": v.party_gstin, **row,
                                "reverse_charge": "N"})
                elif is_b2cl_invoice(party_gstin=None, inter=inter,
                                     invoice_value=v.value):
                    b2cl.append(row)
                else:
                    _b2cs_add(b2cs, v, rate, amt, 1)
            else:
                row = _note_row(v, rate, amt)
                if registered:
                    cdnr.append({"gstin": v.party_gstin, **row})
                elif _original_is_b2cl(v, company_state):
                    cdnur.append({"ur_type": "B2CL", **row})
                else:
                    _b2cs_add(b2cs, v, rate, amt, -1)

    b2cs_rows = [b2cs[k] for k in sorted(b2cs, key=lambda k: (k[0], k[1]))]
    exemp_rows = [{"description": d, "nil_rated": exemp[(i, r)],
                   "exempted": ZERO, "non_gst": ZERO}
                  for i, r, d in EXEMP_ROWS]
    hsn_b2b, hsn_b2c = _hsn_rows(hsn[True]), _hsn_rows(hsn[False])
    docs = docs_rows(sel)

    sections = {"b2b": b2b, "b2cl": b2cl, "b2cs": b2cs_rows, "cdnr": cdnr,
                "cdnur": cdnur, "exemp": exemp_rows, "hsn_b2b": hsn_b2b,
                "hsn_b2c": hsn_b2c, "docs": docs}
    totals = {name: _section_total(sections[name])
              for name in ("b2b", "b2cl", "b2cs", "cdnr", "cdnur", "hsn_b2b",
                           "hsn_b2c")}
    nil = money(sum((r["nil_rated"] for r in exemp_rows), ZERO))
    totals["exemp"] = {"taxable": nil, "igst": ZERO, "cgst": ZERO,
                       "sgst": ZERO, "cess": ZERO}
    overall = _zero()
    for name, sign in (("b2b", 1), ("b2cl", 1), ("b2cs", 1), ("cdnr", -1),
                       ("cdnur", -1)):
        _add(overall, totals[name], sign)
    totals["overall"] = overall
    return {"sections": sections, "totals": totals}


def _invoice_row(v: GstVoucher, rate: Decimal, amt: Mapping) -> dict:
    return {"voucher_id": v.id, "party_name": v.party_name,
            "invoice_no": v.doc_no, "invoice_date": v.date,
            "invoice_value": v.value, "place_of_supply": v.place_of_supply,
            "rate": rate, **{k: amt[k] for k in MONEY_KEYS}}


def _note_row(v: GstVoucher, rate: Decimal, amt: Mapping) -> dict:
    return {"voucher_id": v.id, "party_name": v.party_name,
            "note_no": v.doc_no, "note_date": v.date, "note_type": "C",
            "note_value": v.value,
            "original_invoice_no": v.original_invoice_no,
            "original_invoice_date": v.original_invoice_date,
            "place_of_supply": v.place_of_supply, "rate": rate,
            **{k: amt[k] for k in MONEY_KEYS}}


def _b2cs_add(acc: Dict, v: GstVoucher, rate: Decimal, amt: Mapping,
              sign: int) -> None:
    key = (v.place_of_supply or "", rate)
    row = acc.setdefault(key, {"type": "OE",
                               "place_of_supply": v.place_of_supply,
                               "rate": rate, **_zero()})
    _add(row, amt, sign)


def _hsn_add(acc: Dict, v: GstVoucher, sign: int) -> None:
    for ln in v.lines:
        rate = Decimal(ln.gst_rate).normalize()
        code = (ln.hsn or "").strip() or None
        key = (code or "", rate, ln.uqc or "")
        row = acc.setdefault(key, {"hsn": code, "rate": rate, "uqc": ln.uqc,
                                   "total_qty": Decimal("0.000"),
                                   **_zero(), "_names": set()})
        _add(row, {"taxable": ln.taxable, "igst": ln.igst, "cgst": ln.cgst,
                   "sgst": ln.sgst, "cess": ln.cess}, sign)
        if ln.qty is not None:
            row["total_qty"] = (row["total_qty"] + sign * Decimal(ln.qty)
                                ).quantize(Decimal("0.001"))
        names = v.item_names.get((code, rate), ())
        row["_names"].update(names if names else ("",))


def _hsn_rows(acc: Dict) -> List[dict]:
    out = []
    for key in sorted(acc, key=lambda k: (k[0] == "", k[0], k[1], k[2])):
        row = dict(acc[key])
        names = row.pop("_names")
        row["description"] = (next(iter(names)) if len(names) == 1 and row["hsn"]
                              else "")
        row["total_value"] = money(row["taxable"] + row["igst"] + row["cgst"]
                                   + row["sgst"] + row["cess"])
        out.append({k: row[k] for k in ("hsn", "description", "uqc",
                                         "total_qty", "total_value", "rate",
                                         "taxable", "igst", "cgst", "sgst",
                                         "cess")})
    return out


def docs_rows(sel: Selection) -> List[dict]:
    """Document summary per voucher series (voucher type) used in the period:
    sales invoices and credit notes, by our own number. ``cancelled`` counts
    the numbers in the range that are not live documents: cancelled
    vouchers, cancel contras / reversal vouchers (they take a number from the
    series) and originals reversed within the period."""
    series: Dict[Tuple[str, str], List[GstVoucher]] = {}
    for v in sel.documents:
        if v.nature in DOC_NATURE:
            series.setdefault((v.nature, str(v.voucher_type_id)), []).append(v)
    out = []
    for (nature, _), vs in sorted(series.items(),
                                  key=lambda kv: (kv[0][0] != SALES, kv[0][1])):
        nums = sorted((v.number for v in vs), key=_number_key)
        out.append({"nature": DOC_NATURE[nature], "from": nums[0],
                    "to": nums[-1], "total": len(vs),
                    "cancelled": sum(1 for v in vs
                                     if v.id in sel.cancelled_ids)})
    return out


def _section_total(rows: Iterable[Mapping]) -> Dict[str, Decimal]:
    t = _zero()
    for r in rows:
        _add(t, r)
    return t


# --- GSTR-3B (C-C5) ----------------------------------------------------------------
def gstr3b(sel: Selection, *, company_state: str,
           itc: Optional[Mapping[str, Decimal]] = None) -> dict:
    """The 3B summary from books. 3.1(a) outward taxable (rate > 0) net of
    credit notes; 3.1(c) 0% outward net; 3.1(d) inward supplies under reverse
    charge net of their debit notes; 4A(3) the ITC on that reverse charge
    (books); 4A(5) ITC from forward-charge purchases net of debit notes
    (``itc_basis = books``); 5 0% inward by supply type; 6.1 set-off.

    ``itc`` (plan 0018 D-C7): per-head ITC to use for 4A(5) instead of the
    books — the reconciliation's ``eligible`` over non-RCM vouchers (E-C7);
    4A(3) stays books; ``itc_basis`` then says ``reconciliation``.

    E-C7: net = A(3) + A(5) − B(2) (3.1(d) is shown, never subtracted). In 6.1
    the forward-charge liability (3.1(a)) is set off from that net credit;
    each head's reverse-charge tax is reported apart as ``rcm`` and is always
    paid in cash (ITC never sets it off)."""
    a, c = _zero(), ZERO
    d = _zero()
    a3 = {h: ZERO for h in HEADS}
    a5 = {h: ZERO for h in HEADS}
    inward = {"inter": ZERO, "intra": ZERO}
    for v in sel.included:
        sign = 1 if v.nature in (SALES, PURCHASE) else -1
        for rate, amt in _rate_groups(v.lines):
            if v.nature in OUTWARD:
                if rate == 0:
                    c = money(c + sign * amt["taxable"])
                else:
                    _add(a, amt, sign)
            else:
                if v.reverse_charge:
                    _add(d, amt, sign)
                    for h in HEADS:
                        a3[h] = money(a3[h] + sign * amt[h])
                else:
                    for h in HEADS:
                        a5[h] = money(a5[h] + sign * amt[h])
                if rate == 0:
                    side = "inter" if inward_inter(v, company_state) else "intra"
                    inward[side] = money(inward[side] + sign * amt["taxable"])
    if itc is not None:
        a5 = {h: money(itc.get(h, ZERO)) for h in HEADS}
    zero_heads = {h: ZERO for h in HEADS}
    b2 = dict(zero_heads)
    net = {h: money(a3[h] + a5[h] - b2[h]) for h in HEADS}
    liability = {h: a[h] for h in HEADS}
    heads = set_off(liability, net)
    for row, (h, _name) in zip(heads, _HEAD_NAMES):
        rcm = money(d[h])
        row["rcm"] = {"liability": rcm, "cash": max(rcm, ZERO)}
    return {
        "3_1": {"a": a, "b": _zero(), "c": {"taxable": c}, "d": d,
                "e": {"taxable": ZERO}},
        "4": {"a3": a3, "a5": a5, "b2": b2, "d": dict(zero_heads),
              "net": net},
        "5": inward,
        "6_1": {"heads": heads},
        "itc_basis": "books" if itc is None else "reconciliation",
    }


_HEAD_NAMES = (("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST"),
               ("cess", "Cess"))


def set_off(liability: Mapping[str, Decimal],
            credit: Mapping[str, Decimal]) -> List[dict]:
    """Pay each head's liability from ITC in the legal order (CGST Act s.49(5),
    Rule 88A), then cash.

    1. IGST credit → IGST, then CGST, then SGST (IGST credit is used up first).
    2. CGST credit → CGST, then IGST.   3. SGST credit → SGST, then IGST.
    CGST never pays SGST or vice versa; cess credit pays only cess.
    A negative liability or credit (notes exceeding the period's invoices)
    counts as zero here. ``carry_forward`` is the credit left per head.
    """
    due = {h: max(money(liability.get(h, ZERO)), ZERO) for h in HEADS}
    left = {h: max(money(credit.get(h, ZERO)), ZERO) for h in HEADS}
    paid = {h: {c: ZERO for c in HEADS} for h in HEADS}

    def use(cred: str, head: str) -> None:
        amt = min(left[cred], due[head])
        if amt > 0:
            left[cred] -= amt
            due[head] -= amt
            paid[head][cred] += amt

    for cred, order in (("igst", ("igst", "cgst", "sgst")),
                        ("cgst", ("cgst", "igst")),
                        ("sgst", ("sgst", "igst")),
                        ("cess", ("cess",))):
        for head in order:
            use(cred, head)
    out = []
    for h, name in _HEAD_NAMES:
        paid_by = {"igst": money(paid[h]["igst"]),
                   "cgst": money(paid[h]["cgst"]),
                   "sgst": money(paid[h]["sgst"]),
                   "cess": money(paid[h]["cess"])}
        out.append({"head": name, "liability": money(liability.get(h, ZERO)),
                    "paid_by": paid_by, "cash": money(due[h]),
                    "carry_forward": money(left[h])})
    return out


# --- registers (C-C6) ----------------------------------------------------------------
REGISTER_NATURES = {"output": OUTWARD, "input": INWARD}


def register(sel: Selection, kind: str, *,
             party_ledger_id: Optional[uuid.UUID] = None,
             gst_rate: Optional[Decimal] = None) -> dict:
    """One row per (voucher, rate); notes as negative rows; totals over the
    filtered rows."""
    natures = REGISTER_NATURES[kind]
    want_rate = None if gst_rate is None else Decimal(gst_rate).normalize()
    rows = []
    for v in sel.included:
        if v.nature not in natures:
            continue
        if party_ledger_id is not None and v.party_ledger_id != party_ledger_id:
            continue
        sign = -1 if v.nature in NOTES else 1
        for rate, amt in _rate_groups(v.lines):
            if want_rate is not None and rate != want_rate:
                continue
            signed = {k: money(sign * amt[k]) for k in MONEY_KEYS}
            rows.append({
                "voucher_id": v.id, "number": v.number, "type": v.nature,
                "date": v.date, "party_name": v.party_name,
                "gstin": v.party_gstin, "invoice_no": v.doc_no,
                "place_of_supply": v.place_of_supply, "rate": rate, **signed,
                "total": money(sum(signed.values(), ZERO)),
                "reverse_charge": v.reverse_charge})
    totals = _section_total(rows)
    totals["total"] = money(sum((r["total"] for r in rows), ZERO))
    return {"rows": rows, "totals": totals}
