"""Plan 0008 BE1 — one invoice, one live document per company.

Needs the test Postgres; the queue is inline, so uploads are read at once.
"""
from __future__ import annotations

from app import deps
from app.domain import document_status as ds
from conftest import _FakeExtractor, after_extraction
from test_documents import _org_two_companies
from test_upload_security import PDF, _post, _rows


class _Reads(_FakeExtractor):
    """Reads each file as the fake invoice, with the fields set for its name."""

    def __init__(self):
        self.fields = {}

    def extract(self, file_bytes, filename):
        [invoice] = super().extract(file_bytes, filename)
        return [invoice.model_copy(update=f)
                for f in self.fields.get(filename, [{}])]


def _setup(client):
    org, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    reader = _Reads()
    client.app.dependency_overrides[deps.get_extractor] = lambda: reader
    return org, a, b, reader


def _send(client, name, data=None):
    """Upload one file (distinct bytes per name unless given)."""
    data = data or PDF + name.encode()
    [entry] = after_extraction(client, _post(
        client, "/api/v1/extract", (name, data, "application/pdf")))
    return entry


def test_the_same_invoice_scanned_again_is_rejected(client, engine):
    org, a, _b, reader = _setup(client)
    reader.fields = {
        "first.pdf": [{"invoice_number": "SH01/26-27/1595"}],
        # how a second scan might read the same bill
        "rescan.pdf": [{"invoice_number": " sh1-26-27-1595 ",
                        "party_gstin": "07aaaaa0000a1z5"}]}
    assert _send(client, "first.pdf")["status"] == ds.EXTRACTED
    second = _send(client, "rescan.pdf")

    assert second["status"] == ds.REJECTED_DUPLICATE
    [reason] = [e for e in second["invoices"][0]["exceptions"]
                if e["code"] == "DUPLICATE_DOCUMENT"]
    assert "first.pdf" in reason["message"]
    rows = {r.filename: r for r in _rows(engine, org, a)}
    assert {(r.party_gstin, r.invoice_number) for r in rows.values()} == {
        ("07AAAAA0000A1Z5", "SH126271595")}
    # neither bridging nor reviewing it unchanged can bring it back
    url = f"/api/v1/documents/{second['id']}"
    assert client.post(f"{url}/bridge").status_code == 409
    assert client.put(f"{url}/extraction",
                      json={"invoices": [{}]}).status_code == 409
    assert client.get(url).json()["vouchers"] == []
    # a third scan is reported against the original, not the earlier reject
    reader.fields["third.pdf"] = reader.fields["first.pdf"]
    third = _send(client, "third.pdf")
    assert third["status"] == ds.REJECTED_DUPLICATE
    assert "first.pdf" in third["invoices"][0]["exceptions"][-1]["message"]


def test_a_different_invoice_or_company_is_unaffected(client):
    _org, _a, b, reader = _setup(client)
    reader.fields = {"number.pdf": [{"invoice_number": "INV-2"}],
                     "supplier.pdf": [{"party_gstin": "27BBBBB0000B1Z5"}]}
    for name in ("first.pdf", "number.pdf", "supplier.pdf"):
        assert _send(client, name)["status"] == ds.EXTRACTED, name
    client.post("/api/v1/session/active-company", json={"company_id": b})
    assert _send(client, "first.pdf")["status"] == ds.EXTRACTED


def test_an_incomplete_or_multi_invoice_reading_is_not_matched(client, engine):
    org, a, _b, reader = _setup(client)
    reader.fields = {
        "no-gstin-1.pdf": [{"party_gstin": ""}],
        "no-gstin-2.pdf": [{"party_gstin": ""}],
        "no-number-1.pdf": [{"invoice_number": " / "}],
        "no-number-2.pdf": [{"invoice_number": " / "}],
        "two-bills.pdf": [{}, {"invoice_number": "INV-2"}],
        "two-bills-again.pdf": [{}, {"invoice_number": "INV-2"}]}
    for name in reader.fields:
        assert _send(client, name)["status"] == ds.EXTRACTED, name
    assert {(r.party_gstin, r.invoice_number)
            for r in _rows(engine, org, a)} == {(None, None)}


def test_the_same_file_is_still_one_document(client, engine):
    org, a, _b, _reader = _setup(client)
    first = _send(client, "inv.pdf", PDF)
    again = _send(client, "again.pdf", PDF)
    assert (again["id"], again["duplicate"], again["status"]) == (
        first["id"], True, ds.EXTRACTED)
    assert len(_rows(engine, org, a)) == 1
    # a rejected re-scan is also the stored copy of its own bytes
    rejected = _send(client, "rescan.pdf")
    repeat = _send(client, "rescan.pdf")
    assert (repeat["id"], repeat["status"]) == (
        rejected["id"], ds.REJECTED_DUPLICATE)
    assert len(_rows(engine, org, a)) == 2
