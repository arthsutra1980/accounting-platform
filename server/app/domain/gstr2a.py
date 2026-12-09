"""Read a GSTR-2A Excel download from the GST portal into Invoice records.

SOP 11.3. GSTR-2A carries supplier, invoice and tax fields but **no HSN and no
stock detail**, so everything sourced here posts money-only (see
``classify._determine_entry_mode``).

The portal's column headers vary between download vintages and between the
B2B / B2BA / CDNR sheets, so columns are matched by normalised alias rather
than exact string. Anything that cannot be mapped is reported as an exception
on the affected row instead of being guessed at (SOP 4 assumption rule).
"""
from __future__ import annotations

import io
import re
from itertools import islice
from typing import Dict, List, Optional

from openpyxl import load_workbook

from .config import COMPANY, STATE_CODES, STATE_NAME_TO_CODE
from shared.models import Invoice, LineItem, Assumption, Exception_, TaxBreakup
from .validate import state_code_from_gstin

# Sheets that carry inward B2B supplies. Amendment/credit-note sheets are read
# too; a credit note simply arrives with negative values.
_SHEET_HINTS = ("b2b", "cdnr", "b2ba", "cdnra")

# canonical field -> accepted header aliases (normalised: lowercase, alnum only)
_ALIASES: Dict[str, tuple] = {
    "gstin": (
        "gstinofsupplier", "gstinuinofsupplier", "suppliergstin", "gstin",
        "gstinuin",
    ),
    "party_name": (
        "tradelegalname", "legalname", "tradename", "nameofsupplier",
        "suppliername", "supplier",
    ),
    "invoice_number": (
        "invoicenumber", "invoiceno", "invoicedetailsinvoicenumber",
        "notenumber", "creditnotenumber", "documentnumber", "docno",
    ),
    "invoice_date": (
        "invoicedate", "invoicedetailsinvoicedate", "notedate", "documentdate",
        "docdate",
    ),
    "invoice_total": (
        "invoicevaluers", "invoicevalue", "totalinvoicevalue", "notevalue",
        "documentvalue",
    ),
    "place_of_supply": ("placeofsupply", "pos", "supplytype"),
    "rate": ("rate", "ratepercent", "gstrate", "taxrate"),
    "taxable_value": ("taxablevalue", "taxablevaluers", "taxableamount"),
    "igst": ("integratedtaxpaid", "integratedtax", "igst", "igstamount"),
    "cgst": ("centraltaxpaid", "centraltax", "cgst", "cgstamount"),
    "sgst": (
        "stateutterritorytaxpaid", "stateutterritorytax", "stateuttaxpaid",
        "stateuttax", "statetaxpaid", "statetax", "sgst", "sgstamount",
        "sgstutgst", "sgstutgstamount", "utgst",
    ),
    "cess": ("cesspaid", "cess", "cessamount"),
    "reverse_charge": ("reversecharge", "supplyattractreversecharge"),
    # CDNR sheets: "Note type" C / D (credit / debit note) — used by the
    # reconciliation reader (``read_portal``), ignored by ``parse_gstr2a``
    "note_type": ("notetype", "notetypecreditdebit", "typeofnote",
                  "documenttype", "doctype"),
}

_REQUIRED = ("gstin", "invoice_number", "invoice_date", "taxable_value")

# Read limits, far above a real 2A download (about 25 columns).
_MAX_ROWS = 100_000          # across all sheets read
_MAX_COLUMNS = 128


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _num(v) -> Optional[float]:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.\-]", "", str(v))
    try:
        return float(s)
    except ValueError:
        return None


def _date(v) -> tuple:
    """Return (iso, display). Accepts real datetimes and dd-mm-yyyy strings."""
    if v is None or v == "":
        return "", ""
    if hasattr(v, "year") and hasattr(v, "month"):
        return v.strftime("%Y-%m-%d"), v.strftime("%d-%b-%Y")
    s = str(v).strip()
    m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$", s)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            import datetime
            dt = datetime.date(y, mo, d)
            return dt.strftime("%Y-%m-%d"), dt.strftime("%d-%b-%Y")
        except ValueError:
            return "", ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        import datetime
        try:
            dt = datetime.date(*(int(x) for x in m.groups()))
            return dt.strftime("%Y-%m-%d"), dt.strftime("%d-%b-%Y")
        except ValueError:
            return "", ""
    return "", ""


def _map_header_row(row) -> Dict[str, int]:
    """Map canonical field -> column index for one candidate header row."""
    found: Dict[str, int] = {}
    for idx, cell in enumerate(row):
        n = _norm(cell)
        if not n:
            continue
        for field, aliases in _ALIASES.items():
            if field in found:
                continue
            if n in aliases:
                found[field] = idx
                break
    return found


def _find_header(rows) -> tuple:
    """GSTR-2A downloads carry 3-5 title/banner rows above the real header, and
    sometimes a two-tier header. Scan the first 15 rows and keep the mapping
    that resolves the most fields."""
    best: Dict[str, int] = {}
    best_at = -1
    for i, row in enumerate(rows[:15]):
        m = _map_header_row(row)
        if len(m) > len(best):
            best, best_at = m, i
    return best, best_at


def _data_rows(file_bytes: bytes):
    """Yield ``(sheet title, row, colmap)`` for every row under the header of
    every B2B-style sheet in the workbook (blank/total rows included)."""
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    try:
        sheets = [ws for ws in wb.worksheets
                  if any(h in _norm(ws.title) for h in _SHEET_HINTS)]
        if not sheets:
            sheets = list(wb.worksheets)      # unnamed/renamed export — try all

        row_budget = _MAX_ROWS
        for ws in sheets:
            # read_only openpyxl pads every row and column out to the furthest
            # cell, so a tiny file with one far-away cell would expand to
            # billions.
            rows = [list(r) for r in islice(
                ws.iter_rows(values_only=True, max_col=_MAX_COLUMNS),
                row_budget + 1)]
            if len(rows) > row_budget:
                raise ValueError(
                    f"workbook has more than {_MAX_ROWS} rows; split the "
                    f"download")
            row_budget -= len(rows)
            if not rows:
                continue
            colmap, header_at = _find_header(rows)
            missing = [f for f in _REQUIRED if f not in colmap]
            if missing:
                continue                      # not a data sheet; skip quietly
            for r in rows[header_at + 1:]:
                yield ws.title, r, colmap
    finally:
        wb.close()


def parse_gstr2a(file_bytes: bytes, filename: str) -> List[Invoice]:
    """Parse every B2B-style sheet in the workbook into money-only Invoices."""
    invoices: List[Invoice] = []
    for sheet, r, colmap in _data_rows(file_bytes):
        inv = _row_to_invoice(r, colmap, filename, sheet)
        if inv is not None:
            invoices.append(inv)
    return invoices


def _cell(row, colmap, field):
    idx = colmap.get(field)
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _row_to_invoice(row, colmap, filename: str, sheet: str) -> Optional[Invoice]:
    gstin = str(_cell(row, colmap, "gstin") or "").strip().upper()
    number = str(_cell(row, colmap, "invoice_number") or "").strip()
    taxable = _num(_cell(row, colmap, "taxable_value"))

    # blank / total / continuation rows
    if not gstin and not number:
        return None
    if taxable is None and not number:
        return None
    if _norm(gstin).startswith("total") or _norm(number).startswith("total"):
        return None

    inv = Invoice(
        source_file=f"{filename} [{sheet}]",
        ocr_engine="gstr2a-excel",
        source="gstr2a",
        direction="purchase",          # 2A is an inward-supply statement
        entry_mode="accounting",
        party_gstin=gstin,
        party_name=str(_cell(row, colmap, "party_name") or "").strip(),
        invoice_number=number,
    )

    sc = state_code_from_gstin(gstin)
    if sc:
        inv.party_state_code = sc
        inv.party_state = STATE_CODES[sc]

    iso, disp = _date(_cell(row, colmap, "invoice_date"))
    inv.invoice_date, inv.invoice_date_display = iso, disp

    _set_place_of_supply(inv, _cell(row, colmap, "place_of_supply"))

    rate = _num(_cell(row, colmap, "rate"))
    igst = _num(_cell(row, colmap, "igst")) or 0.0
    cgst = _num(_cell(row, colmap, "cgst")) or 0.0
    sgst = _num(_cell(row, colmap, "sgst")) or 0.0
    cess = _num(_cell(row, colmap, "cess")) or 0.0

    if rate is None and taxable:
        # 2A does not always print the rate; derive it from the tax actually paid
        tax_paid = igst + cgst + sgst
        if tax_paid:
            rate = round(tax_paid / taxable * 100, 2)
            inv.assumptions.append(Assumption(
                field="gst_rate", value=f"{rate}%",
                reason="Rate column absent in GSTR-2A; derived from tax paid / "
                       "taxable value."))

    # one synthetic line so downstream tax computation and rate-wise ledger
    # selection work exactly as they do for a scanned invoice
    inv.items.append(LineItem(
        description=f"GSTR-2A supply @ {rate or 0}%",
        taxable_value=taxable or 0.0,
        amount=taxable or 0.0,
        gst_rate=rate,
    ))
    inv.taxable_total = round(taxable or 0.0, 2)

    # what the supplier actually uploaded — drives the SOP 10 tax-head check
    inv.printed_tax = TaxBreakup(cgst=cgst, sgst=sgst, igst=igst, cess=cess)

    total = _num(_cell(row, colmap, "invoice_total"))
    if total is not None:
        inv.invoice_total = total

    rc = str(_cell(row, colmap, "reverse_charge") or "").strip().upper()
    if rc in ("Y", "YES"):
        inv.exceptions.append(Exception_(
            code="REVERSE_CHARGE", severity="warning",
            message="GSTR-2A marks this supply as attracting reverse charge; "
                    "tax is payable by the recipient. Verify the posting."))

    if not taxable:
        inv.exceptions.append(Exception_(
            code="MISSING_TAXABLE_VALUE", severity="error",
            message="Taxable value is missing or unreadable in the GSTR-2A row."))

    inv.raw_text = " | ".join(str(c) for c in row if c not in (None, ""))
    return inv


def _set_place_of_supply(inv: Invoice, raw):
    """POS in 2A is usually "27-Maharashtra"; sometimes just a name or a code."""
    s = str(raw or "").strip()
    if s:
        m = re.match(r"^\s*(\d{1,2})\s*[-–]\s*(.+)$", s)
        if m:
            code = m.group(1).zfill(2)
            if code in STATE_CODES:
                inv.place_of_supply_code = code
                inv.place_of_supply = STATE_CODES[code]
                return
        code = STATE_NAME_TO_CODE.get(s.lower())
        if code:
            inv.place_of_supply_code = code
            inv.place_of_supply = STATE_CODES[code]
            return
        if s.isdigit() and s.zfill(2) in STATE_CODES:
            inv.place_of_supply_code = s.zfill(2)
            inv.place_of_supply = STATE_CODES[s.zfill(2)]
            return
    # inward supply: place of supply is the recipient's (our) state
    inv.place_of_supply = COMPANY.state
    inv.place_of_supply_code = COMPANY.state_code
    inv.assumptions.append(Assumption(
        field="place_of_supply", value=COMPANY.state,
        reason="Place of Supply not present/parseable in the GSTR-2A row; "
               "inferred as the company's state for an inward supply."))


# --- reconciliation reader (plan 0018 D3, contract D-C2) ------------------------------
# The same sheets, header aliases and row skipping as ``parse_gstr2a``, but the
# output is the source-agnostic ``gst_recon.PortalInvoice``: rows of one
# document (GSTIN, doc no., doc type) within a sheet become one document with
# per-rate lines; money stays ``Decimal`` (never float); a missing rate is
# derived from tax ÷ taxable and flagged ``rate_derived``; a row whose rate
# cannot be derived (no taxable value) is kept and flagged ``unreadable``.
import datetime  # noqa: E402
from decimal import Decimal, InvalidOperation  # noqa: E402

from . import gst_recon  # noqa: E402

# Rates the portal uses; a derived rate within 0.05 of one snaps to it.
_GST_RATES = tuple(Decimal(x) for x in (
    "0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28"))
_CENT = Decimal("0.01")


class PortalFileError(ValueError):
    """The file holds no readable portal document (→ 422, nothing saved)."""


def _dec(v) -> Optional[Decimal]:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        d = Decimal(str(v))
    else:
        s = re.sub(r"[^\d.\-]", "", str(v))
        if not s:
            return None
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None
    return d if d.is_finite() else None


def _money(v) -> Decimal:
    d = _dec(v)
    return abs(d).quantize(_CENT) if d is not None else Decimal("0.00")


def _text(v, limit: int) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v if v is not None else "").strip()[:limit]


def _pos_code(raw) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^\s*(\d{1,2})\b", s)
    if m and m.group(1).zfill(2) in STATE_CODES:
        return m.group(1).zfill(2)
    return STATE_NAME_TO_CODE.get(s.lower())


def _doc_type(sheet: str, raw_type) -> str:
    if "cdn" not in _norm(sheet):
        return gst_recon.INVOICE
    t = _norm(raw_type)
    if t.startswith("d"):
        return gst_recon.DEBIT_NOTE
    return gst_recon.CREDIT_NOTE        # "C" / "Credit Note" / not printed


def _rate(raw, taxable: Decimal, tax: Decimal):
    """(rate, flag): the printed rate, else tax ÷ taxable snapped to a GST
    rate (``rate_derived``), else None (``unreadable``)."""
    rate = _dec(raw)
    if rate is not None:
        return rate.normalize() if rate == rate.to_integral() else rate, None
    if not taxable:
        return None, gst_recon.UNREADABLE
    derived = (tax / taxable * 100).quantize(_CENT)
    for r in _GST_RATES:
        if abs(derived - r) <= Decimal("0.05"):
            derived = r
            break
    return derived, gst_recon.RATE_DERIVED


def read_portal(file_bytes: bytes) -> List["gst_recon.PortalInvoice"]:
    """Read a GSTR-2A download into ``PortalInvoice`` documents (D-C2).

    ``row_no`` is the document's ordinal in the file (1, 2, …). Raises
    ``PortalFileError`` when the workbook cannot be read or holds no
    document."""
    try:
        rows = list(_data_rows(file_bytes))
    except ValueError as exc:
        raise PortalFileError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - any unreadable workbook
        raise PortalFileError("The file is not a readable Excel workbook") \
            from exc

    docs: List[dict] = []
    by_key: Dict[tuple, dict] = {}
    for sheet, row, colmap in rows:
        gstin = _text(_cell(row, colmap, "gstin"), 32).upper()
        number = _text(_cell(row, colmap, "invoice_number"), 64)
        taxable_raw = _dec(_cell(row, colmap, "taxable_value"))
        if not gstin and not number:
            continue                                  # blank / continuation
        if taxable_raw is None and not number:
            continue
        if _norm(gstin).startswith("total") or _norm(number).startswith(
                "total"):
            continue
        doc_type = _doc_type(sheet, _cell(row, colmap, "note_type"))
        taxable = _money(taxable_raw)
        heads = {h: _money(_cell(row, colmap, h))
                 for h in ("igst", "cgst", "sgst", "cess")}
        rate, flag = _rate(_cell(row, colmap, "rate"), taxable,
                           heads["igst"] + heads["cgst"] + heads["sgst"])
        line = gst_recon.Line(rate=rate, taxable=taxable, **heads)

        key = (sheet, gstin, number.upper(), doc_type)
        doc = by_key.get(key)
        if doc is not None and any(ln.rate == rate for ln in doc["lines"]):
            doc = None                     # same rate again: a second document
        if doc is None:
            iso, _ = _date(_cell(row, colmap, "invoice_date"))
            rc = _text(_cell(row, colmap, "reverse_charge"), 8).upper()
            value = _dec(_cell(row, colmap, "invoice_total"))
            doc = {"sheet": _text(sheet, 64), "doc_type": doc_type,
                   "supplier_gstin": gstin,
                   "supplier_name": _text(_cell(row, colmap, "party_name"),
                                          256) or None,
                   "doc_no": number,
                   "doc_date": (datetime.date.fromisoformat(iso)
                                if iso else None),
                   "doc_value": (abs(value).quantize(_CENT)
                                 if value is not None else None),
                   "place_of_supply": _pos_code(
                       _cell(row, colmap, "place_of_supply")),
                   "reverse_charge": rc in ("Y", "YES"),
                   "lines": [], "flags": set()}
            by_key[key] = doc
            docs.append(doc)
        doc["lines"].append(line)
        if flag:
            doc["flags"].add(flag)

    if not docs:
        raise PortalFileError(
            "No supplier invoice or note could be read from the file (expected "
            "a GSTR-2A B2B / CDNR sheet with supplier GSTIN, invoice number, "
            "date and taxable value)")
    out = []
    for n, d in enumerate(docs, start=1):
        flags = tuple(f for f in gst_recon.FLAGS if f in d["flags"])
        out.append(gst_recon.PortalInvoice(
            row_no=n, lines=tuple(d.pop("lines")), flags=flags,
            **{k: v for k, v in d.items() if k != "flags"}))
    return out
