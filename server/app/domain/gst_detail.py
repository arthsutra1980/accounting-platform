"""GST detail of a sales/purchase voucher (plan 0018 A2, ADR-0039). Pure: no ORM,
no I/O; ``Decimal`` money through ``app.domain.money`` (HALF_UP, ADR-0021).

  * ``normalise_invoice_no`` — the key the duplicate guard and Phase D compare on.
  * ``place_of_supply`` — the state code a sales/purchase voucher is booked to.
  * ``build_gst_lines`` — the per-(rate, HSN) breakdown of a composed entry (item
    lines, or one money-only line). Line sums equal the voucher's tax ledger
    amounts exactly: heads are the sum of the per-line taxes, and round-off never
    enters taxable.
  * ``derive_gst_lines`` — the same breakdown re-derived from a stored voucher's
    ledger heads (+ item lines) for raw-line drafts at post and for the A5
    backfill. Exact, or marked ``complete=False``; it never invents numbers.
  * ``detail_status`` — ``complete`` / ``incomplete`` for one voucher.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import config, stock
from .money import ZERO, quantize_money

KIND_SALES = "sales"
KIND_PURCHASE = "purchase"
KIND_CREDIT_NOTE = "credit_note"       # a Sales invoice's note (plan 0018 B)
KIND_DEBIT_NOTE = "debit_note"         # a Purchase invoice's note

STATUS_COMPLETE = "complete"
STATUS_INCOMPLETE = "incomplete"

INVOICE_NO_MAX = 32

_NORM_RE = re.compile(r"[/\-\s.]")
_NOMINAL_RATE_RE = re.compile(
    r"^(purchase|sales) (?:gst (\d+(?:\.\d+)?)%|exempted)$")


def normalise_invoice_no(raw: Optional[str]) -> str:
    """Upper-case with ``/``, ``-``, spaces and ``.`` removed ('' for None)."""
    return _NORM_RE.sub("", (raw or "")).upper()


def direction(kind: Optional[str]) -> Optional[str]:
    """``sales`` for a sales invoice / credit note, ``purchase`` for a purchase
    invoice / debit note (the side of the books the document is on)."""
    if kind in (KIND_SALES, KIND_CREDIT_NOTE):
        return KIND_SALES
    if kind in (KIND_PURCHASE, KIND_DEBIT_NOTE):
        return KIND_PURCHASE
    return None


def invoice_no(nature: Optional[str], party_invoice_no: Optional[str],
               external_invoice_no: Optional[str], number: Optional[str]
               ) -> Optional[str]:
    """The invoice no. a voucher is known by (plan 0018 A-C4, B-C6): purchase →
    the supplier's; sales → the external one, else our voucher number; credit
    note → our note number (the GST document number); debit note → the
    supplier's credit-note no., else our number; None for every other type."""
    if nature == KIND_PURCHASE:
        return party_invoice_no
    if nature == KIND_SALES:
        return external_invoice_no or number
    if nature == KIND_CREDIT_NOTE:
        return number
    if nature == KIND_DEBIT_NOTE:
        return party_invoice_no or number
    return None


def line_dict(x) -> dict:
    """The wire shape of a GST line (contract A-C4); ``x`` is a ``GstLine`` or
    a ``dto.VoucherGstLine``."""
    return {"line_no": x.line_no, "hsn_sac": x.hsn_sac,
            "gst_rate": stock.fmt_gst(x.gst_rate),
            "taxable_value": str(quantize_money(x.taxable_value)),
            "igst": str(quantize_money(x.igst)),
            "cgst": str(quantize_money(x.cgst)),
            "sgst": str(quantize_money(x.sgst)),
            "cess": str(quantize_money(x.cess)),
            "qty": None if x.qty is None else stock.fmt_qty(x.qty),
            "uqc": x.uqc}


def uqc_for_unit(unit: Optional[str]) -> str:
    """The GST UQC of a stock unit; anything unmapped is ``OTH``."""
    u = (unit or "").strip().upper()
    if u in stock.UNITS:
        return u
    u = config.UNIT_ALIASES.get(u, u)
    return u if u in stock.UNITS else "OTH"


def nominal_rate(ledger_name: Optional[str],
                 kind: Optional[str] = None) -> Optional[Decimal]:
    """The GST rate a per-rate sales/purchase nominal ledger stands for
    ("Sales GST 18%" → 18, "Purchase exempted" → 0); None for any other name
    (or, with ``kind``, for the other direction's nominal; ``kind`` may be a
    note kind, which stands for its side). Those names are
    reserved for the per-rate nominals, so the name alone is reliable."""
    mt = _NOMINAL_RATE_RE.match((ledger_name or "").strip().casefold())
    if kind is not None:
        kind = direction(kind) or kind
    if mt is None or (kind is not None and mt.group(1) != kind):
        return None
    return Decimal(mt.group(2)) if mt.group(2) else ZERO


# head → (output codes, input codes). The input side includes the reverse-
# charge input heads (plan 0018 E-C2): an RCM purchase's tax is purchase tax
# (its Output (RCM) mirror is the liability, not sales tax).
_HEADS = {"cgst": (("OUTPUT_CGST",), ("INPUT_CGST", "INPUT_CGST_RCM")),
          "sgst": (("OUTPUT_SGST",), ("INPUT_SGST", "INPUT_SGST_RCM")),
          "igst": (("OUTPUT_IGST",), ("INPUT_IGST", "INPUT_IGST_RCM"))}
RCM_INPUT_CODES = frozenset(("INPUT_CGST_RCM", "INPUT_SGST_RCM",
                             "INPUT_IGST_RCM", "INPUT_CESS_RCM"))


def tally_ledger_lines(kind: str, rows: Iterable[Tuple[str, Optional[str],
                                                       Decimal, Decimal]]
                       ) -> Tuple[Dict[Decimal, Decimal], Decimal, Decimal,
                                  Decimal]:
    """From a voucher's ledger lines ``(ledger name, ledger code, debit,
    credit)``: the taxable value per rate (the per-rate sales/purchase
    nominals) and the total of each tax head (output heads for sales, input for
    purchase), as ``(taxable_by_rate, cgst, sgst, igst)``. A credit note counts
    like a sales invoice and a debit note like a purchase (its lines mirror
    them: the party is on the other side), amounts positive."""
    taxable: Dict[Decimal, Decimal] = {}
    out_side = direction(kind) == KIND_SALES
    credit_positive = kind in (KIND_SALES, KIND_DEBIT_NOTE)
    heads = {"cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    for name, code, debit, credit in rows:
        rate = nominal_rate(name, kind)
        net = (credit - debit) if credit_positive else (debit - credit)
        if rate is not None:
            taxable[rate] = taxable.get(rate, ZERO) + net
            continue
        for head, (out_codes, in_codes) in _HEADS.items():
            if code in (out_codes if out_side else in_codes):
                heads[head] += net
    return taxable, heads["cgst"], heads["sgst"], heads["igst"]


# Cess heads (plan 0018 E-C2): sales → Output Cess; purchase → Input Cess and
# its reverse-charge input head.
_CESS_CODES = (("OUTPUT_CESS",), ("INPUT_CESS", "INPUT_CESS_RCM"))


def tally_cess(kind: str, rows: Iterable[Tuple[str, Optional[str], Decimal,
                                               Decimal]]) -> Decimal:
    """The cess total of a voucher's ledger lines (same rows and sign rule as
    ``tally_ledger_lines``)."""
    out_side = direction(kind) == KIND_SALES
    credit_positive = kind in (KIND_SALES, KIND_DEBIT_NOTE)
    codes = _CESS_CODES[0] if out_side else _CESS_CODES[1]
    total = ZERO
    for _name, code, debit, credit in rows:
        if code in codes:
            total += (credit - debit) if credit_positive else (debit - credit)
    return total


def line_from_dict(d: Mapping[str, object]) -> GstLine:
    """The inverse of ``line_dict`` (a preview line → a ``GstLine``)."""
    return GstLine(
        line_no=int(d["line_no"]), hsn_sac=d["hsn_sac"],
        gst_rate=Decimal(d["gst_rate"]), taxable_value=Decimal(d["taxable_value"]),
        igst=Decimal(d["igst"]), cgst=Decimal(d["cgst"]),
        sgst=Decimal(d["sgst"]), cess=Decimal(d["cess"]),
        qty=None if d["qty"] is None else Decimal(d["qty"]), uqc=d["uqc"])


def place_of_supply(kind: str, company_state: Optional[str],
                    party_state: Optional[str], choice: str = "auto"
                    ) -> Optional[str]:
    """The place-of-supply state code, or None when it cannot be known.

    Purchase → the company's state. Sales → the customer's state; a customer
    with no state falls back to the company's. An explicit entry-time
    ``intra`` pins the supply to the company's state (that is what makes it a
    CGST+SGST supply) and ``inter`` to the customer's state, so the stored code
    never contradicts the tax split. A note counts as its invoice's side."""
    kind = direction(kind) or kind
    company, party = (company_state or "").strip(), (party_state or "").strip()
    if kind == KIND_PURCHASE:
        return company or None
    if choice == "intra":
        return company or None
    if choice == "inter":
        return party or None
    return party or company or None


@dataclass(frozen=True)
class GstLine:
    line_no: int
    hsn_sac: Optional[str]
    gst_rate: Decimal
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal = ZERO
    qty: Optional[Decimal] = None
    uqc: Optional[str] = None


@dataclass(frozen=True)
class ItemTax:
    """One item line with its per-line tax (the composer's C6 numbers)."""
    hsn_sac: Optional[str]
    unit: Optional[str]
    qty: Optional[Decimal]
    gst_rate: Decimal
    taxable: Decimal
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    igst: Decimal = ZERO
    cess: Decimal = ZERO                   # plan 0018 E3


def _order(lines: List[GstLine]) -> List[GstLine]:
    lines = sorted(lines, key=lambda x: (x.gst_rate, x.hsn_sac is None,
                                         x.hsn_sac or ""))
    return [replace(x, line_no=i) for i, x in enumerate(lines, start=1)]


def build_gst_lines(*, items: Optional[Sequence[ItemTax]] = None,
                    taxable: Optional[Decimal] = None,
                    gst_rate: Optional[Decimal] = None,
                    cgst: Decimal = ZERO, sgst: Decimal = ZERO,
                    igst: Decimal = ZERO, cess: Decimal = ZERO
                    ) -> List[GstLine]:
    """Per-(rate, HSN) lines of a composed entry. With ``items``: item lines are
    grouped on (rate, HSN) and their per-line taxes summed (so the lines add up
    to the voucher's heads exactly); qty/UQC are kept when every item of a group
    shares one UQC, else dropped. Money-only (``taxable`` + ``gst_rate`` + the
    entry's tax): one line, HSN null, no qty/UQC."""
    if items:
        groups: Dict[Tuple[Decimal, Optional[str]], List[ItemTax]] = {}
        for it in items:
            groups.setdefault((it.gst_rate, it.hsn_sac or None), []).append(it)
        out = []
        for (rate, hsn), rows in groups.items():
            uqcs = {uqc_for_unit(r.unit) for r in rows}
            one_uqc = len(uqcs) == 1 and all(r.qty is not None for r in rows)
            out.append(GstLine(
                line_no=0, hsn_sac=hsn, gst_rate=rate,
                taxable_value=quantize_money(sum((r.taxable for r in rows),
                                                 ZERO)),
                igst=quantize_money(sum((r.igst for r in rows), ZERO)),
                cgst=quantize_money(sum((r.cgst for r in rows), ZERO)),
                sgst=quantize_money(sum((r.sgst for r in rows), ZERO)),
                cess=quantize_money(sum((r.cess for r in rows), ZERO)),
                qty=(sum((r.qty for r in rows), ZERO) if one_uqc else None),
                uqc=(next(iter(uqcs)) if one_uqc else None)))
        return _order(out)
    if taxable is None or gst_rate is None:
        raise ValueError("a money-only entry needs taxable and gst_rate")
    return [GstLine(line_no=1, hsn_sac=None, gst_rate=gst_rate,
                    taxable_value=quantize_money(taxable),
                    igst=quantize_money(igst), cgst=quantize_money(cgst),
                    sgst=quantize_money(sgst), cess=quantize_money(cess))]


# ---------------------------------------------------------------------------
# derivation from a stored voucher (post-time for raw-line drafts, A5 backfill)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DerivedItem:
    """A stored item line (its ``value`` is the taxable value)."""
    hsn_sac: Optional[str]
    unit: Optional[str]
    qty: Optional[Decimal]
    gst_rate: Optional[Decimal]
    value: Decimal


@dataclass(frozen=True)
class Derivation:
    lines: List[GstLine]
    complete: bool
    reason: Optional[str] = None


def _tax_of(taxable: Decimal, rate: Decimal, intra: bool
            ) -> Tuple[Decimal, Decimal, Decimal]:
    """(cgst, sgst, igst) of one taxable amount, as the composer rounds it."""
    if intra:
        c = quantize_money(taxable * rate / Decimal(200))
        return c, c, ZERO
    return ZERO, ZERO, quantize_money(taxable * rate / Decimal(100))


def derive_gst_lines(*, taxable_by_rate: Mapping[Decimal, Decimal],
                     cgst: Decimal, sgst: Decimal, igst: Decimal,
                     items: Iterable[DerivedItem] = (),
                     cess: Decimal = ZERO) -> Derivation:
    """Rebuild the GST lines of a voucher from what its ledger lines say:
    taxable per rate (the sales/purchase nominals), the total per tax head and,
    optionally, its item lines. Each item line is taxed as the composer does and
    grouped on (rate, HSN); taxable the items do not cover (per rate) becomes an
    HSN-less line. The heads are authoritative: the result is accepted only when
    its tax sums to them exactly — a difference of at most one paisa per line is
    pushed onto the largest line (printed-invoice rounding) — otherwise
    ``complete=False`` and no lines are returned."""
    bad = lambda why: Derivation([], False, why)        # noqa: E731
    rates = {r: quantize_money(t) for r, t in taxable_by_rate.items()
             if quantize_money(t) != ZERO}
    if not rates:
        return bad("no sales/purchase value lines")
    if any(t < ZERO for t in rates.values()):
        return bad("negative sales/purchase value")
    cgst, sgst, igst = (quantize_money(x) for x in (cgst, sgst, igst))
    if igst != ZERO and (cgst != ZERO or sgst != ZERO):
        return bad("both IGST and CGST/SGST present")
    intra = igst == ZERO

    covered: Dict[Decimal, Decimal] = {}
    cand: List[ItemTax] = []
    items = list(items)
    only_rate = next(iter(rates)) if len(rates) == 1 else None
    for it in items:
        rate = it.gst_rate if it.gst_rate is not None else only_rate
        if rate is None or rate not in rates:
            return bad("item line rate does not match the sales/purchase "
                       "lines")
        value = quantize_money(it.value)
        c, s, i = _tax_of(value, rate, intra)
        cand.append(ItemTax(hsn_sac=it.hsn_sac or None, unit=it.unit,
                            qty=it.qty, gst_rate=rate, taxable=value,
                            cgst=c, sgst=s, igst=i))
        covered[rate] = covered.get(rate, ZERO) + value
    for rate, total in rates.items():
        rest = total - covered.get(rate, ZERO)
        if rest < ZERO:
            return bad("item values exceed the sales/purchase lines")
        if rest > ZERO:
            c, s, i = _tax_of(rest, rate, intra)
            cand.append(ItemTax(hsn_sac=None, unit=None, qty=None,
                                gst_rate=rate, taxable=rest, cgst=c, sgst=s,
                                igst=i))
    lines = build_gst_lines(items=cand)
    # items with no unit/qty must not claim a UQC
    lines = [replace(x, qty=None, uqc=None) if x.hsn_sac is None else x
             for x in lines]
    diffs = (cgst - sum((x.cgst for x in lines), ZERO),
             sgst - sum((x.sgst for x in lines), ZERO),
             igst - sum((x.igst for x in lines), ZERO))
    if any(d != ZERO for d in diffs):
        slack = Decimal("0.01") * len(lines)
        if any(abs(d) > slack for d in diffs):
            return bad("tax on the voucher does not match its value lines")
        big = max(range(len(lines)), key=lambda k: lines[k].taxable_value)
        lines[big] = replace(lines[big], cgst=lines[big].cgst + diffs[0],
                             sgst=lines[big].sgst + diffs[1],
                             igst=lines[big].igst + diffs[2])
        if any(x.cgst < ZERO or x.sgst < ZERO or x.igst < ZERO
               for x in lines):
            return bad("tax on the voucher does not match its value lines")
    # cess (plan 0018 E3): the ledgers give only its total, so it can be
    # placed only when the voucher has one GST line; it is never spread.
    cess = quantize_money(cess)
    if cess != ZERO:
        if cess < ZERO or len(lines) != 1:
            return bad("cess cannot be split across the voucher's GST lines")
        lines[0] = replace(lines[0], cess=cess)
    return Derivation(lines, True)


def detail_status(*, kind: str, has_lines: bool, place: Optional[str],
                  party_registered: bool, invoice_no: Optional[str],
                  invoice_date) -> str:
    """``complete`` when the lines were derivable, the place of supply is known
    and (a purchase from a registered supplier) the supplier's invoice no. and
    date are present; else ``incomplete``."""
    if not has_lines or not place:
        return STATUS_INCOMPLETE
    if (kind == KIND_PURCHASE and party_registered
            and not (invoice_no and invoice_date)):
        return STATUS_INCOMPLETE
    return STATUS_COMPLETE


def lines_balance(lines: Sequence[GstLine], cgst: Decimal, sgst: Decimal,
                  igst: Decimal) -> bool:
    """Whether ``lines`` add up to the voucher's tax heads exactly."""
    return (sum((x.cgst for x in lines), ZERO) == quantize_money(cgst)
            and sum((x.sgst for x in lines), ZERO) == quantize_money(sgst)
            and sum((x.igst for x in lines), ZERO) == quantize_money(igst))
