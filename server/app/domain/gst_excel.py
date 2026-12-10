"""Excel workbooks for the GST page (plan 0018 C3, contract C-C8).

Built from the dicts ``app.domain.gst_returns`` returns; nothing is
recomputed here. Same openpyxl style as ``excel_export`` (bold white header on
blue, frozen header row, real date cells).

GSTR-1: one sheet per section, named and headed as the GST offline tool's
Excel template (``b2b``, ``b2cl``, ``b2cs``, ``cdnr``, ``cdnur``, ``exemp``,
``hsn(b2b)``, ``hsn(b2c)``, ``docs``). The template's own sheets carry only
the columns the tool needs (it computes the tax amounts itself), so the tax
amount columns — and, for notes, the original invoice no./date — are added
AFTER the template's columns; the template columns keep their order. The
template's three summary rows above the header are not written (the portal
upload path is deferred, D-015).

Text cells that a spreadsheet would read as a formula (``=``, ``+``, ``-``,
``@`` first) are written with a leading apostrophe.
"""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from typing import Iterable, List, Mapping, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .config import STATE_CODES

_HEAD_FONT = Font(bold=True, color="FFFFFF")
_HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
_BOLD = Font(bold=True)
_DATE_FMT = "DD-MMM-YYYY"
_MONEY_FMT = "#,##0.00"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

TAX_COLS = ["Integrated Tax Amount", "Central Tax Amount",
            "State/UT Tax Amount"]

GSTR1_SHEETS = {
    "b2b": ["GSTIN/UIN of Recipient", "Receiver Name", "Invoice Number",
            "Invoice date", "Invoice Value", "Place Of Supply",
            "Reverse Charge", "Applicable % of Tax Rate", "Invoice Type",
            "E-Commerce GSTIN", "Rate", "Taxable Value", "Cess Amount"]
    + TAX_COLS,
    "b2cl": ["Invoice Number", "Invoice date", "Invoice Value",
             "Place Of Supply", "Applicable % of Tax Rate", "Rate",
             "Taxable Value", "Cess Amount", "E-Commerce GSTIN"] + TAX_COLS,
    "b2cs": ["Type", "Place Of Supply", "Applicable % of Tax Rate", "Rate",
             "Taxable Value", "Cess Amount", "E-Commerce GSTIN"] + TAX_COLS,
    "cdnr": ["GSTIN/UIN of Recipient", "Receiver Name", "Note Number",
             "Note Date", "Note Type", "Place Of Supply", "Reverse Charge",
             "Note Supply Type", "Note Value", "Applicable % of Tax Rate",
             "Rate", "Taxable Value", "Cess Amount"] + TAX_COLS
    + ["Original Invoice Number", "Original Invoice date"],
    "cdnur": ["UR Type", "Note Number", "Note Date", "Note Type",
              "Place Of Supply", "Note Value", "Applicable % of Tax Rate",
              "Rate", "Taxable Value", "Cess Amount"] + TAX_COLS
    + ["Original Invoice Number", "Original Invoice date"],
    "exemp": ["Description", "Nil Rated Supplies",
              "Exempted(other than nil rated/non GST supply)",
              "Non-GST Supplies"],
    "hsn(b2b)": ["HSN", "Description", "UQC", "Total Quantity",
                 "Total Value", "Rate", "Taxable Value",
                 "Integrated Tax Amount", "Central Tax Amount",
                 "State/UT Tax Amount", "Cess Amount"],
    "hsn(b2c)": ["HSN", "Description", "UQC", "Total Quantity",
                 "Total Value", "Rate", "Taxable Value",
                 "Integrated Tax Amount", "Central Tax Amount",
                 "State/UT Tax Amount", "Cess Amount"],
    "docs": ["Nature of Document", "Sr. No. From", "Sr. No. To",
             "Total Number", "Cancelled"],
}

REGISTER_HEADERS = ["Date", "Voucher No.", "Type", "Party", "GSTIN",
                    "Invoice No.", "Place Of Supply", "Rate", "Taxable Value",
                    "IGST", "CGST", "SGST", "Cess", "Total", "Reverse charge"]

_TYPE_LABEL = {"sales": "Sales", "purchase": "Purchase",
               "credit_note": "Credit Note", "debit_note": "Debit Note"}


def pos_label(code: Optional[str]) -> Optional[str]:
    """``21`` → ``21-Odisha`` (the template's place-of-supply format)."""
    if not code:
        return None
    name = STATE_CODES.get(code)
    return f"{code}-{name}" if name else code


def _safe(value):
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _sheet(wb: Workbook, title: str, headers: Sequence[str],
           rows: Iterable[Sequence], *, first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(list(headers))
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = _HEAD_FONT
        cell.fill = _HEAD_FILL
    ws.freeze_panes = "A2"
    for row in rows:
        ws.append([_safe(x) for x in row])
    for col in ws.iter_cols(min_row=2):
        for cell in col:
            if isinstance(cell.value, date):
                cell.number_format = _DATE_FMT
            elif isinstance(cell.value, Decimal):
                cell.number_format = _MONEY_FMT
    for i, h in enumerate(headers, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = \
            max(12, min(len(h) + 2, 40))
    return ws


def _bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _taxes(r: Mapping) -> List:
    return [r["igst"], r["cgst"], r["sgst"]]


def gstr1_workbook(sections: Mapping[str, List[Mapping]]) -> bytes:
    wb = Workbook()
    s = sections
    _sheet(wb, "b2b", GSTR1_SHEETS["b2b"], (
        [r["gstin"], r["party_name"], r["invoice_no"], r["invoice_date"],
         r["invoice_value"], pos_label(r["place_of_supply"]),
         r["reverse_charge"], None, "Regular B2B", None, r["rate"],
         r["taxable"], r["cess"]] + _taxes(r) for r in s["b2b"]), first=True)
    _sheet(wb, "b2cl", GSTR1_SHEETS["b2cl"], (
        [r["invoice_no"], r["invoice_date"], r["invoice_value"],
         pos_label(r["place_of_supply"]), None, r["rate"], r["taxable"],
         r["cess"], None] + _taxes(r) for r in s["b2cl"]))
    _sheet(wb, "b2cs", GSTR1_SHEETS["b2cs"], (
        [r["type"], pos_label(r["place_of_supply"]), None, r["rate"],
         r["taxable"], r["cess"], None] + _taxes(r) for r in s["b2cs"]))
    _sheet(wb, "cdnr", GSTR1_SHEETS["cdnr"], (
        [r["gstin"], r["party_name"], r["note_no"], r["note_date"],
         r["note_type"], pos_label(r["place_of_supply"]), "N", "Regular B2B",
         r["note_value"], None, r["rate"], r["taxable"], r["cess"]]
        + _taxes(r) + [r["original_invoice_no"], r["original_invoice_date"]]
        for r in s["cdnr"]))
    _sheet(wb, "cdnur", GSTR1_SHEETS["cdnur"], (
        [r["ur_type"], r["note_no"], r["note_date"], r["note_type"],
         pos_label(r["place_of_supply"]), r["note_value"], None, r["rate"],
         r["taxable"], r["cess"]] + _taxes(r)
        + [r["original_invoice_no"], r["original_invoice_date"]]
        for r in s["cdnur"]))
    _sheet(wb, "exemp", GSTR1_SHEETS["exemp"], (
        [r["description"], r["nil_rated"], r["exempted"], r["non_gst"]]
        for r in s["exemp"]))
    for name, key in (("hsn(b2b)", "hsn_b2b"), ("hsn(b2c)", "hsn_b2c")):
        _sheet(wb, name, GSTR1_SHEETS[name], (
            [r["hsn"], r["description"] or None, r["uqc"] or "NA",
             r["total_qty"], r["total_value"], r["rate"], r["taxable"],
             r["igst"], r["cgst"], r["sgst"], r["cess"]] for r in s[key]))
    _sheet(wb, "docs", GSTR1_SHEETS["docs"], (
        [r["nature"], r["from"], r["to"], r["total"], r["cancelled"]]
        for r in s["docs"]))
    return _bytes(wb)


def gstr3b_workbook(b: Mapping, *, period_label: str,
                    company_gstin: str) -> bytes:
    """One sheet laid out as the 3B form's tables 3.1, 4, 5 and 6.1."""
    wb = Workbook()
    ws = wb.active
    ws.title = "GSTR-3B"
    ws.append([f"GSTR-3B summary — {period_label}"])
    ws.append([f"GSTIN: {company_gstin or '—'}",
               "ITC as per books (not yet reconciled with GSTR-2B)"])
    ws["A1"].font = _BOLD

    def table(title: str, headers: Sequence[str], rows: Iterable[Sequence]):
        ws.append([])
        ws.append([title])
        ws.cell(row=ws.max_row, column=1).font = _BOLD
        ws.append(list(headers))
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=ws.max_row, column=c)
            cell.font = _HEAD_FONT
            cell.fill = _HEAD_FILL
        for r in rows:
            ws.append(list(r))
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, Decimal):
                    cell.number_format = _MONEY_FMT

    t = b["3_1"]
    five = ("taxable", "igst", "cgst", "sgst", "cess")

    def heads(d, keys=five):
        return [d.get(k) for k in keys]

    table("3.1 Details of outward supplies and inward supplies liable to "
          "reverse charge",
          ["Nature of Supplies", "Total Taxable Value", "Integrated Tax",
           "Central Tax", "State/UT Tax", "Cess"],
          [["(a) Outward taxable supplies (other than zero rated, nil rated "
            "and exempted)"] + heads(t["a"]),
           ["(b) Outward taxable supplies (zero rated)"] + heads(t["b"]),
           ["(c) Other outward supplies (nil rated, exempted)",
            t["c"]["taxable"]],
           ["(d) Inward supplies (liable to reverse charge)"] + heads(t["d"]),
           ["(e) Non-GST outward supplies", t["e"]["taxable"]]])
    f = b["4"]
    four = ("igst", "cgst", "sgst", "cess")
    table("4. Eligible ITC",
          ["Details", "Integrated Tax", "Central Tax", "State/UT Tax", "Cess"],
          [["(A)(3) Inward supplies liable to reverse charge"]
           + heads(f.get("a3") or {}, four),
           ["(A)(5) All other ITC"] + heads(f["a5"], four),
           ["(B)(2) ITC reversed — others"] + heads(f["b2"], four),
           ["(C) Net ITC available (A) − (B)"] + heads(f["net"], four),
           ["(D) Ineligible ITC"] + heads(f["d"], four)])
    table("5. Values of exempt, nil-rated and non-GST inward supplies",
          ["Nature of supplies", "Inter-State supplies",
           "Intra-State supplies"],
          [["From a supplier under composition scheme, exempt and nil rated "
            "supply", b["5"]["inter"], b["5"]["intra"]]])
    table("6.1 Payment of tax",
          ["Description", "Tax payable", "Paid through ITC: Integrated Tax",
           "Central Tax", "State/UT Tax", "Cess", "Tax paid in cash",
           "ITC carried forward", "Reverse charge: tax payable",
           "Reverse charge: paid in cash"],
          [[h["head"], h["liability"], h["paid_by"]["igst"],
            h["paid_by"]["cgst"], h["paid_by"]["sgst"],
            h["paid_by"].get("cess"), h["cash"], h["carry_forward"],
            (h.get("rcm") or {}).get("liability"),
            (h.get("rcm") or {}).get("cash")]
           for h in b["6_1"]["heads"]])
    ws.column_dimensions["A"].width = 60
    for col in "BCDEFGHIJ":
        ws.column_dimensions[col].width = 16
    return _bytes(wb)


def register_workbook(reg: Mapping, *, kind: str) -> bytes:
    wb = Workbook()
    title = "Output Register" if kind == "output" else "Input Register"
    rows = [[r["date"], r["number"], _TYPE_LABEL.get(r["type"], r["type"]),
             r["party_name"], r["gstin"], r["invoice_no"],
             pos_label(r["place_of_supply"]), r["rate"], r["taxable"],
             r["igst"], r["cgst"], r["sgst"], r["cess"], r["total"],
             "Y" if r.get("reverse_charge") else "N"]
            for r in reg["rows"]]
    t = reg["totals"]
    rows.append(["Total", None, None, None, None, None, None, None,
                 t["taxable"], t["igst"], t["cgst"], t["sgst"], t["cess"],
                 t["total"]])
    ws = _sheet(wb, title, REGISTER_HEADERS, rows, first=True)
    for cell in ws[ws.max_row]:
        cell.font = _BOLD
    return _bytes(wb)
