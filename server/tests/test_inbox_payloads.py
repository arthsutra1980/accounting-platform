"""Plan 0008 BE3 — what GET /documents and GET /documents/{id} give the inbox.

Needs the test Postgres; the queue is inline, so uploads are read at once.
"""
from __future__ import annotations

from app import deps
from app.domain import document_status as ds
from test_accounting_api import _create_fy
from test_bridge_route import (SELLER_GSTIN, _document, _extractor, _items,
                               _org_two_companies, _reading)
from test_invoice_dedupe import _send, _setup

DOCS = "/api/v1/documents"


def _company(client, company_id):
    client.post("/api/v1/session/active-company",
                json={"company_id": company_id})


def _detail(client, doc_id):
    r = client.get(f"{DOCS}/{doc_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _rows(client):
    return {d["id"]: d for d in client.get(DOCS).json()["documents"]}


def test_fields_new_party_flag_and_linked_vouchers(client):
    _org, a, _b = _org_two_companies(client)
    _company(client, a)
    _create_fy(client)
    doc = _document(client, _reading("Seller One"))

    before = _detail(client, doc)
    [fields] = before["invoices"]
    assert (fields["party_name"], fields["party_gstin"],
            fields["invoice_number"], fields["invoice_date"]) == (
        "Seller One", SELLER_GSTIN, "INV-1", "2026-04-10")
    [item] = fields["items"]
    assert (item["description"], item["quantity"], item["rate"],
            item["taxable_value"], item["gst_rate"]) == (
        "Widget", 1, 100, 100, 18)
    assert "hsn_sac" in item
    assert fields["taxable_total"] == 100 and fields["invoice_total"] == 118
    assert fields["cgst"] + fields["sgst"] + fields["igst"] == 18
    assert (fields["party_is_new"], fields["party_gstin_known"]) == (True, False)
    assert (before["kind"], before["confidence"], before["vouchers"],
            before["duplicate"], before["stock_masters"]) == (
        "invoice", None, [], None, "deferred")
    assert before["extraction"]["invoices"]          # unchanged for the frontend
    row = _rows(client)[doc]
    assert (row["party_name"], row["invoice_number"], row["total"],
            row["invoice_count"], row["vouchers"]) == (
        "Seller One", "INV-1", 118, 1, [])
    assert "extraction" not in row and "invoices" not in row

    [made] = _items(client, doc)
    after = _detail(client, doc)
    [linked] = after["vouchers"]
    assert (linked["id"], linked["status"], linked["number"]) == (
        made["voucher_id"], "draft", None)
    assert _rows(client)[doc]["vouchers"] == after["vouchers"]
    assert (after["invoices"][0]["party_is_new"],
            after["invoices"][0]["party_gstin_known"]) == (False, True)

    posted = client.post(f"/api/v1/vouchers/{made['voucher_id']}/post")
    assert posted.status_code == 200, posted.text
    [linked] = _rows(client)[doc]["vouchers"]
    assert linked["status"] == "posted" and linked["number"]

    # the bridge matches a valid GSTIN first (plan 0011): a known GSTIN
    # under another spelling is NOT a new party
    reading = _reading("Seller One Ltd", number="INV-2")
    client.app.dependency_overrides[deps.get_extractor] = (
        lambda: _extractor([reading]))
    other = _send(client, "other.pdf")["id"]        # different bytes
    [fields] = _detail(client, other)["invoices"]
    assert (fields["party_is_new"], fields["party_gstin_known"]) == (False, True)

    # the reviewed reading is what is shown
    r = client.put(f"{DOCS}/{other}/extraction",
                   json={"invoices": [{"party_name": "Seller One"}]})
    assert r.status_code == 200, r.text
    assert r.json()["invoices"][0]["party_is_new"] is False
    assert _rows(client)[other]["party_name"] == "Seller One"


def test_a_rejected_duplicate_names_the_original(client):
    _org, _a, _b, _reader = _setup(client)
    first = _send(client, "first.pdf")
    second = _send(client, "rescan.pdf")
    assert second["status"] == ds.REJECTED_DUPLICATE

    duplicate = _detail(client, second["id"])["duplicate"]
    assert (duplicate["original_document_id"],
            duplicate["original_filename"]) == (first["id"], "first.pdf")
    assert "first.pdf" in duplicate["reason"]
    assert _detail(client, first["id"])["duplicate"] is None

    # with the original discarded, only the recorded reason remains
    assert client.delete(f"{DOCS}/{first['id']}").status_code == 204
    duplicate = _detail(client, second["id"])["duplicate"]
    assert duplicate["original_document_id"] is None and duplicate["reason"]


def test_another_company_sees_neither_documents_nor_parties(client):
    _org, a, b = _org_two_companies(client)
    _company(client, a)
    _create_fy(client)
    a_doc = _document(client, _reading("Seller One"))
    _items(client, a_doc)                    # A now has the party and a draft

    _company(client, b)
    assert client.get(f"{DOCS}/{a_doc}").status_code == 404
    assert _rows(client) == {}
    b_doc = _document(client, _reading("Seller One"))
    [fields] = _detail(client, b_doc)["invoices"]
    assert (fields["party_is_new"], fields["party_gstin_known"]) == (True, False)
    assert list(_rows(client)) == [b_doc]
    assert _rows(client)[b_doc]["vouchers"] == []
