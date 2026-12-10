"""Stock domain rules (plan 0012 BE2, ADR-0030) — pure, no ORM, no I/O (P3/P4).

  * the fixed UQC unit list, the HSN/SAC rule, GST-rate parsing + its wire
    format (``"18"``, ``"0.25"``);
  * item-name normalisation (NFC, strip control/format/bidi characters, trim,
    collapse whitespace) — the **stored** form, 1–120 characters;
  * qty / rate / value parsing with the column ranges (→ ``StockInputError``,
    a 422);
  * periodic **weighted-average** valuation per FY (``valuation``) and the
    S1 ``status`` rule;
  * the post-time item invariant (Σ item values ≤ nominal net) message;
  * per-line tax for an item entry (C6 per line, summed per head, one nominal
    per distinct rate).

All money is ``Decimal`` and rounds HALF_UP via ``app.domain.money``.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional

from .money import (MONEY_QUANTUM, QTY_QUANTUM, RATE_QUANTUM, ZERO,
                    quantize_money, round_to_rupee)

UNITS = ("NOS", "PCS", "BOX", "SET", "PAC", "KGS", "GMS", "TON", "LTR", "MLT",
         "MTR", "CMS", "SQM", "SQF", "BAG", "BTL", "CAN", "DOZ", "PRS", "ROL",
         "OTH")
DEFAULT_UNIT = "NOS"
GST_RATES = tuple(Decimal(x) for x in ("0", "0.25", "3", "5", "12", "18", "28",
                                       "40"))
NAME_MAX = 120

KIND_OPENING = "opening"
KIND_PURCHASE = "purchase"
KIND_SALES = "sales"
# plan 0018 B: a credit note's items come back in (+), a debit note's go out (−)
KIND_SALES_RETURN = "sales_return"
KIND_PURCHASE_RETURN = "purchase_return"
OUTWARD_KINDS = (KIND_SALES, KIND_PURCHASE_RETURN)

STATUS_OK = "ok"
STATUS_LOW = "low"
STATUS_NEGATIVE = "negative"

MAX_QTY = Decimal("999999999999999.999")         # NUMERIC(18,3)
MAX_RATE = Decimal("99999999999999.9999")        # NUMERIC(18,4)
MAX_MONEY = Decimal("9999999999999999.99")       # NUMERIC(18,2)
AVG_QUANTUM = Decimal("0.0001")

_WS = re.compile(r"\s+")


class StockInputError(ValueError):
    """A malformed stock input (→ 422; the message names the field)."""


# --- formatting ----------------------------------------------------------------
def fmt_qty(d: Decimal) -> str:
    return str(Decimal(d).quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP))


def fmt_rate(d: Decimal) -> str:
    return str(Decimal(d).quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP))


def fmt_money(d: Decimal) -> str:
    return str(quantize_money(d))


def fmt_gst(rate: Optional[Decimal]) -> Optional[str]:
    """``"18"``, ``"0.25"`` — never ``"18.0000"`` / ``"1.8E+1"``."""
    if rate is None:
        return None
    r = Decimal(rate).normalize()
    return f"{r:f}"


# --- stock groups ------------------------------------------------------------------
def group_defaults(groups, group) -> dict:
    """Copy-on-create (plan 0015 D-B1): the ``hsn_sac`` / ``gst_rate`` body
    values for a new item in ``group``, each from the nearest group up the chain
    that has one; a value no group has is left out. ``groups`` = all of the
    company's (rows with id, parent_id, hsn_sac, gst_rate)."""
    by_id = {g.id: g for g in groups}
    out: dict = {}
    seen: set = set()
    while group is not None and group.id not in seen:
        seen.add(group.id)
        if "hsn_sac" not in out and group.hsn_sac:
            out["hsn_sac"] = group.hsn_sac
        if "gst_rate" not in out and group.gst_rate is not None:
            out["gst_rate"] = fmt_gst(group.gst_rate)
        cess = getattr(group, "cess_rate", None)       # plan 0018 E-C1
        if "cess_rate" not in out and cess is not None:
            out["cess_rate"] = fmt_gst(cess)
        group = by_id.get(group.parent_id)
    return out


# --- names -------------------------------------------------------------------------
def normalize_name(raw: Any, field: str = "name") -> str:
    """The stored form of an item name: NFC, control/format (incl. bidi)
    characters removed, whitespace collapsed, trimmed; 1–120 characters."""
    if not isinstance(raw, str):
        raise StockInputError(f"{field} must be a string")
    s = unicodedata.normalize("NFC", raw)
    s = "".join(" " if ch in "\t\n\r\x0b\x0c" else ch for ch in s)
    s = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cf"))
    s = _WS.sub(" ", s).strip()
    if not s:
        raise StockInputError(f"{field} is required")
    if len(s) > NAME_MAX:
        raise StockInputError(
            f"{field} must be at most {NAME_MAX} characters")
    return s


# --- scalar fields -----------------------------------------------------------------
def parse_unit(raw: Any) -> str:
    if raw is None:
        return DEFAULT_UNIT
    if not isinstance(raw, str) or raw.strip().upper() not in UNITS:
        raise StockInputError(f"unit must be one of {', '.join(UNITS)}")
    return raw.strip().upper()


def parse_hsn(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise StockInputError("hsn_sac must be a string of digits")
    s = raw.strip()
    if not s:
        return None
    if not s.isascii() or not s.isdigit() or len(s) not in (4, 6, 8):
        raise StockInputError("hsn_sac must be 4, 6 or 8 digits")
    return s


def _decimal(raw: Any, field: str) -> Decimal:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise StockInputError(f"{field} is required")
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise StockInputError(
            f"{field} must be a decimal string like \"10.5\"")
    try:
        d = Decimal(raw.strip() if isinstance(raw, str) else raw)
    except InvalidOperation as exc:
        raise StockInputError(
            f"{field} must be a decimal string like \"10.5\"") from exc
    if not d.is_finite():
        raise StockInputError(f"{field} must be a finite number")
    return d


def parse_gst_rate(raw: Any, field: str = "gst_rate") -> Decimal:
    d = _decimal(raw, field)
    if d not in GST_RATES:
        raise StockInputError(
            f"{field} must be one of 0, 0.25, 3, 5, 12, 18, 28, 40")
    return d


CESS_MAX = Decimal("400")
CESS_QUANTUM = Decimal("0.0001")


def parse_cess_rate(raw: Any, field: str = "cess_rate") -> Optional[Decimal]:
    """An ad-valorem cess % (plan 0018 E-C1/E-C3): a decimal string from 0 to
    400 with at most 4 decimal places; ``None`` / blank → None (no cess)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    d = _decimal(raw, field)
    if d < 0 or d > CESS_MAX:
        raise StockInputError(f"{field} must be from 0 to 400")
    if d != d.quantize(CESS_QUANTUM, rounding=ROUND_HALF_UP):
        raise StockInputError(f"{field} must have at most 4 decimal places")
    return d.quantize(CESS_QUANTUM)


def _scaled(d: Decimal, field: str, quantum: Decimal, places: int,
            maximum: Decimal) -> Decimal:
    if d != d.quantize(quantum, rounding=ROUND_HALF_UP):
        raise StockInputError(
            f"{field} must have at most {places} decimal places")
    if d > maximum:
        raise StockInputError(f"{field} is too large")
    return d.quantize(quantum)


def parse_reorder(raw: Any) -> Optional[Decimal]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    d = _decimal(raw, "reorder_level")
    if d < 0:
        raise StockInputError("reorder_level must not be negative")
    return _scaled(d, "reorder_level", QTY_QUANTUM, 3, MAX_QTY)


def parse_qty(raw: Any, field: str = "qty") -> Decimal:
    d = _decimal(raw, field)
    if d <= 0:
        raise StockInputError(f"{field} must be greater than 0")
    return _scaled(d, field, QTY_QUANTUM, 3, MAX_QTY)


def parse_rate(raw: Any, field: str = "rate") -> Decimal:
    d = _decimal(raw, field)
    if d <= 0:
        raise StockInputError(f"{field} must be greater than 0")
    return _scaled(d, field, RATE_QUANTUM, 4, MAX_RATE)


def parse_value(raw: Any, field: str = "value") -> Decimal:
    d = _decimal(raw, field)
    if d < 0:
        raise StockInputError(f"{field} must not be negative")
    return _scaled(d, field, MONEY_QUANTUM, 2, MAX_MONEY)


# --- valuation (periodic weighted average per FY) -----------------------------------
@dataclass(frozen=True)
class Valuation:
    open_qty: Decimal
    open_value: Decimal
    pur_qty: Decimal
    pur_value: Decimal
    sold_qty: Decimal
    close_qty: Decimal
    avg_cost: Optional[Decimal]
    close_value: Decimal


def valuation(*, open_qty: Decimal = ZERO, open_value: Decimal = ZERO,
              pur_qty: Decimal = ZERO, pur_value: Decimal = ZERO,
              sold_qty: Decimal = ZERO) -> Valuation:
    """Plan 0012 Decisions: ``avail = open + pur``; ``close_qty = avail_qty −
    sold_qty``; ``avg_cost = avail_value/avail_qty`` (4 dp, display only, None
    when avail_qty ≤ 0); ``close_value = q(close_qty × avail_value /
    avail_qty)`` (multiply first, one HALF_UP) when both quantities are > 0,
    else 0.00. ``sold_qty`` may be negative (a later-FY reversal of a sale)."""
    avail_qty = open_qty + pur_qty
    avail_value = open_value + pur_value
    close_qty = avail_qty - sold_qty
    if avail_qty > 0:
        avg: Optional[Decimal] = (avail_value / avail_qty).quantize(
            AVG_QUANTUM, rounding=ROUND_HALF_UP)
    else:
        avg = None
    if close_qty > 0 and avail_qty > 0:
        close_value = quantize_money(close_qty * avail_value / avail_qty)
    else:
        close_value = ZERO
    return Valuation(open_qty=open_qty, open_value=open_value, pur_qty=pur_qty,
                     pur_value=pur_value, sold_qty=sold_qty,
                     close_qty=close_qty, avg_cost=avg,
                     close_value=quantize_money(close_value))


def status(close_qty: Decimal, reorder_level: Optional[Decimal]) -> str:
    if close_qty < 0:
        return STATUS_NEGATIVE
    if reorder_level is not None and close_qty < reorder_level:
        return STATUS_LOW
    return STATUS_OK


# --- the post-time invariant ---------------------------------------------------------
def invariant_message(items_total: Decimal, nominal_total: Decimal,
                      voucher_kind: str) -> Optional[str]:
    """None when Σ item values ≤ the sales/purchase nominal net, else the 409
    message (plan 0012 S8)."""
    if quantize_money(items_total) <= quantize_money(nominal_total):
        return None
    return (f"Item lines total ₹{fmt_money(items_total)} but the "
            f"{voucher_kind} lines total only ₹{fmt_money(nominal_total)}")


# --- item entry tax (C6 per line) ------------------------------------------------------
@dataclass(frozen=True)
class ItemLineCalc:
    qty: Decimal
    rate: Decimal
    gst_rate: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


def item_line(qty: Decimal, rate: Decimal, gst_rate: Decimal,
              intra: bool) -> ItemLineCalc:
    """``taxable = q(qty × rate)``; tax per line by C6."""
    taxable = quantize_money(qty * rate)
    cgst = sgst = igst = ZERO
    if intra:
        cgst = quantize_money(taxable * gst_rate / Decimal(200))
        sgst = cgst
    else:
        igst = quantize_money(taxable * gst_rate / Decimal(100))
    return ItemLineCalc(qty=qty, rate=rate, gst_rate=gst_rate, taxable=taxable,
                        cgst=cgst, sgst=sgst, igst=igst)


def item_totals(lines: Iterable[ItemLineCalc]) -> dict:
    """Σ per head + taxable per distinct rate (ascending) + the C6 whole-rupee
    total and signed round-off of the invoice."""
    lines = list(lines)
    by_rate: Dict[Decimal, Decimal] = {}
    for ln in lines:
        by_rate[ln.gst_rate] = by_rate.get(ln.gst_rate, ZERO) + ln.taxable
    cgst = sum((ln.cgst for ln in lines), ZERO)
    sgst = sum((ln.sgst for ln in lines), ZERO)
    igst = sum((ln.igst for ln in lines), ZERO)
    taxable = sum((ln.taxable for ln in lines), ZERO)
    exact = quantize_money(taxable + cgst + sgst + igst)
    total = round_to_rupee(exact)
    return {"by_rate": [(r, quantize_money(by_rate[r]))
                        for r in sorted(by_rate)],
            "taxable": quantize_money(taxable), "cgst": quantize_money(cgst),
            "sgst": quantize_money(sgst), "igst": quantize_money(igst),
            "exact": exact, "invoice_total": total,
            "round_off": quantize_money(total - exact)}


def kind_for_voucher_nature(nature: str) -> Optional[str]:
    """The stock row kind a voucher-type nature produces (None = items not
    allowed on that type)."""
    return {"sales": KIND_SALES, "purchase": KIND_PURCHASE,
            "opening_balance": KIND_OPENING,
            "credit_note": KIND_SALES_RETURN,
            "debit_note": KIND_PURCHASE_RETURN}.get(nature)


def signed(kind: str, qty: Decimal, value: Decimal,
           is_contra: bool) -> tuple[Decimal, Decimal]:
    """The stored sign of a stock row: opening/purchase/sales_return +,
    sales/purchase_return −; a contra negates its original."""
    sign = -1 if (kind in OUTWARD_KINDS) != is_contra else 1
    return qty * sign, value * sign


def lots(rows: Iterable) -> List[dict]:
    """FIFO-readiness helper (NOT a valuer): rebuild the inward lots of an item
    from its stock rows alone — every opening/purchase row is a lot (date, qty,
    value) unless an undo row (``offsets_entry_id``) cancels it."""
    rows = list(rows)
    undone = {r.offsets_entry_id for r in rows if r.offsets_entry_id}
    return [{"date": r.entry_date, "qty": r.qty, "value": r.value,
             "voucher_id": r.voucher_id}
            for r in rows
            if r.kind in (KIND_OPENING, KIND_PURCHASE)
            and r.offsets_entry_id is None and r.id not in undone]
