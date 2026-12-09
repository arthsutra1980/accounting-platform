"""Plan 0018 D3 — the GSTR-2A reader emitting ``PortalInvoice`` (D-C2): the
sample download, multi-rate grouping, credit/debit notes, derived and
underivable rates, and files with nothing to read."""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from openpyxl import Workbook

from app.domain import gst_recon as g
from app.domain import gstr2a

SAMPLE = (Path(__file__).resolve().parents[2] / "assets" / "gstr2a"
          / "GSTR-2A-sample.xlsx")
HEADER = ["GSTIN of supplier", "Trade/Legal name", "Invoice number",
          "Invoice Date", "Invoice Value(₹)", "Place of supply",
          "Reverse charge", "Rate(%)", "Taxable Value", "Integrated Tax paid",
          "Central Tax paid", "State/UT Tax paid", "Cess"]


def _book(sheets):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_sample_file_reads_five_documents_as_printed():
    docs = gstr2a.read_portal(SAMPLE.read_bytes())
    assert [(d.row_no, d.supplier_gstin, d.doc_no, d.doc_date, d.doc_value)
            for d in docs] == [
        (1, "21DIBPK1471D1ZX", "93", date(2026, 5, 8), D("8850.00")),
        (2, "22DFPPG1071A1Z2", "MI-SALES/124", date(2026, 5, 28),
         D("52500.00")),
        (3, "27AAKCS1234M1Z3", "AT/001", date(2026, 5, 5), D("11800.00")),
        (4, "27AAKCS1234M1Z3", "AT/002", date(2026, 5, 9), D("5900.00")),
        (5, "21AAEFV5183H1Z7", "VC/2026/07", date(2026, 5, 12),
         D("23600.00"))]
    assert all(d.doc_type == g.INVOICE and d.sheet == "B2B"
               and d.place_of_supply == "21" and not d.reverse_charge
               and len(d.lines) == 1 for d in docs)
    kediya, mamta, at1, at2, vc = (d.lines[0] for d in docs)
    assert kediya == g.Line(rate=D("18"), taxable=D("7499.95"),
                            cgst=D("674.99"), sgst=D("674.99"))
    assert mamta == g.Line(rate=D("18"), taxable=D("44491.53"),
                           igst=D("8008.47"))
    assert at1 == g.Line(rate=D("18"), taxable=D("10000.00"),
                         igst=D("1800.00"))
    # AT/002 has no rate in the sheet: 900 / 5000 = 18%, flagged
    assert at2 == g.Line(rate=D("18"), taxable=D("5000.00"),
                         igst=D("900.00"))
    assert docs[3].flags == (g.RATE_DERIVED,)
    assert [d.flags for d in docs if d.doc_no != "AT/002"] == [()] * 4
    assert vc.igst == D("3600.00")
    # the "Total" row (taxable 86991.48) is not a document
    assert sum(x.taxable for d in docs for x in d.lines) == D("86991.48")
    # the v1 reader is unchanged
    assert len(gstr2a.parse_gstr2a(SAMPLE.read_bytes(), "s.xlsx")) == 5


def test_multi_rate_rows_group_into_one_document_and_notes():
    data = _book({
        "B2B": [["GSTR-2A"], HEADER,
                ["27AAKCS1234M1Z3", "Acme", "AT/5", "01-05-2026", 2360,
                 "21-Odisha", "Y", 18, 1000, 180, 0, 0, 0],
                ["27AAKCS1234M1Z3", "Acme", "AT/5", "01-05-2026", 2360,
                 "21-Odisha", "Y", 5, 1000, 50, 0, 0, 10],
                ["27AAKCS1234M1Z3", "Acme", "AT/5", "01-05-2026", 2360,
                 "21-Odisha", "Y", 18, 1, 0.18, 0, 0, 0],   # same rate again
                ["21XYZ", "X", "N/1", "02-05-2026", 100, "Odisha", "N",
                 None, None, 0, 0, 0, 0],                  # no taxable
                ["Total", None, None, None, None, None, None, None, 2001]],
        "CDNR": [["GSTIN of supplier", "Trade/Legal name", "Note number",
                  "Note date", "Note type", "Note Value", "Rate",
                  "Taxable Value", "Integrated Tax", "Central Tax",
                  "State/UT Tax", "Cess"],
                 ["27AAKCS1234M1Z3", "Acme", "CN-1", "10-05-2026", "C",
                  -118, 18, -100, -18, 0, 0, 0],
                 ["27AAKCS1234M1Z3", "Acme", "DN-1", "11-05-2026",
                  "Debit Note", 118, 18, 100, 18, 0, 0, 0]],
    })
    docs = gstr2a.read_portal(data)
    assert [(d.row_no, d.doc_no, d.doc_type, len(d.lines)) for d in docs] == [
        (1, "AT/5", g.INVOICE, 2), (2, "AT/5", g.INVOICE, 1),
        (3, "N/1", g.INVOICE, 1), (4, "CN-1", g.CREDIT_NOTE, 1),
        (5, "DN-1", g.DEBIT_NOTE, 1)]
    at5 = docs[0]
    assert at5.reverse_charge and at5.doc_value == D("2360.00")
    assert [ln.rate for ln in at5.lines] == [D("18"), D("5")]
    assert at5.lines[1].cess == D("10.00")
    assert docs[2].flags == (g.UNREADABLE,) and docs[2].lines[0].rate is None
    assert docs[2].place_of_supply == "21"
    cn = docs[3]                                   # stored positive
    assert cn.lines[0] == g.Line(rate=D("18"), taxable=D("100.00"),
                                 igst=D("18.00"))
    assert cn.doc_value == D("118.00") and cn.sign == -1


@pytest.mark.parametrize("data", [
    b"PK\x03\x04 not really a zip",
    None,                                          # workbook with no data sheet
    "header-only",
])
def test_nothing_readable_raises(data):
    if data is None:
        data = _book({"Sheet": [["hello"], ["world"]]})
    elif data == "header-only":
        data = _book({"B2B": [HEADER, ["Total", None, None, None, None, None,
                                       None, None, 0]]})
    with pytest.raises(gstr2a.PortalFileError):
        gstr2a.read_portal(data)
