"""Plan 0018 A4 — the OCR bridge fills the voucher's GST identity: supplier
invoice no./date, party GSTIN snapshot, place of supply and per-(rate, HSN)
lines derived from the classified journal and line items."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from app.domain import config as cfg
from app.domain.validate import gstin_checksum
from shared.models import Invoice, JournalLine, LineItem

from test_extraction_bridge import (_bridge, _document, _fy, _intra_purchase,
                                    _seed, _two_companies)


def _gstin(base14):
    return base14 + gstin_checksum(base14)


GSTIN = _gstin("21AAAAA0000A1Z")


def _setup(db, set_tenant):
    org, a, _b = _two_companies(db)
    set_tenant(org, a)
    _seed(db, org, a)
    return org, a, _fy(db, org, a)


def _inv(**kw):
    inv = _intra_purchase(**kw)
    inv.party_gstin = GSTIN
    return inv


def _lines(v):
    return [(x.hsn_sac, format(x.gst_rate.normalize(), 'f'), x.taxable_value, x.cgst, x.sgst,
             x.igst, x.qty, x.uqc) for x in v.gst_lines]


def test_purchase_fields_without_line_items(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    doc = _document(db, org, a)
    v = _bridge(db, org, a, fy, _inv(), doc.id, company_state_code="21")
    assert (v.party_invoice_no, v.party_invoice_date) == (
        "INV-1", dt.date(2026, 4, 10))
    assert v.external_invoice_no is None
    assert v.party_gstin == GSTIN and v.place_of_supply == "21"
    assert v.gst_detail_status == "complete"
    assert _lines(v) == [(None, "18", D("1000.00"), D("90.00"), D("90.00"),
                          D("0.00"), None, None)]
    assert v.nature == "purchase"


def test_line_items_split_per_rate_and_hsn(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    doc = _document(db, org, a)
    inv = _inv(taxable=200.0, cgst=11.5, sgst=11.5, total=223.0)
    inv.journal[0] = JournalLine(ledger=cfg.purchase_ledger(18), debit=200.0)
    inv.items = [
        LineItem(description="Rod", hsn_sac="7208 ", quantity=2, unit="Kgs",
                 rate=50, amount=100.0, gst_rate=18.0),
        LineItem(description="Bolt", hsn_sac="7318", quantity=4, unit="Nos",
                 rate=25, amount=100.0, gst_rate=5.0)]
    v = _bridge(db, org, a, fy, inv, doc.id, company_state_code="21")
    assert v.gst_detail_status == "complete"
    assert _lines(v) == [
        ("7318", "5", D("100.00"), D("2.50"), D("2.50"), D("0.00"),
         D("4.000"), "NOS"),
        ("7208", "18", D("100.00"), D("9.00"), D("9.00"), D("0.00"),
         D("2.000"), "KGS")]
    heads = {"cgst": D("11.50"), "sgst": D("11.50")}
    assert sum(x.cgst for x in v.gst_lines) == heads["cgst"]
    assert sum(x.sgst for x in v.gst_lines) == heads["sgst"]


def test_missing_supplier_invoice_no_marks_incomplete(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    doc = _document(db, org, a)
    v = _bridge(db, org, a, fy, _inv(number=""), doc.id,
                company_state_code="21")
    assert v.party_invoice_no is None
    assert v.gst_detail_status == "incomplete"      # registered supplier
    assert len(v.gst_lines) == 1                    # lines still derived


def test_unknown_company_state_uses_printed_place_else_incomplete(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    inv = _inv()
    inv.place_of_supply_code = "21"
    v = _bridge(db, org, a, fy, inv, _document(db, org, a).id, item=0)
    assert v.place_of_supply == "21" and v.gst_detail_status == "complete"
    v2 = _bridge(db, org, a, fy, _inv(number="INV-2"),
                 _document(db, org, a).id, item=0)
    assert v2.place_of_supply is None and v2.gst_detail_status == "incomplete"


def test_overlong_invoice_no_and_bad_gstin_are_not_stored(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    inv = _inv(number="X" * 40)
    inv.party_gstin = "21AAAAA0000A1Z9"             # bad checksum
    v = _bridge(db, org, a, fy, inv, _document(db, org, a).id,
                company_state_code="21")
    assert v.party_invoice_no is None and v.party_gstin is None
    assert v.gst_detail_status == "complete"        # unregistered ⇒ no no. needed


def test_sale_invoice_number_is_external_no(db, set_tenant):
    org, a, fy = _setup(db, set_tenant)
    inv = Invoice(
        direction="sale", accounting_classification=cfg.sales_ledger(18),
        dominant_gst_rate=18.0, party_name="Beta Buyers",
        party_gstin=_gstin("29BBBBB0000B1Z"), party_state_code="29",
        invoice_number="INV/2026/9", invoice_date="2026-04-10")
    inv.journal = [
        JournalLine(ledger="Beta Buyers", debit=1180.0),
        JournalLine(ledger=cfg.sales_ledger(18), credit=1000.0),
        JournalLine(ledger=cfg.LEDGER_OUTPUT_IGST, credit=180.0)]
    v = _bridge(db, org, a, fy, inv, _document(db, org, a).id,
                company_state_code="21")
    assert v.nature == "sales"
    assert v.external_invoice_no == "INV/2026/9" and v.party_invoice_no is None
    assert v.place_of_supply == "29" and v.gst_detail_status == "complete"
    assert _lines(v) == [(None, "18", D("1000.00"), D("0.00"), D("0.00"),
                          D("180.00"), None, None)]
