"""Plan 0005 D4.1 — lifecycle stages 6→10 end to end, over HTTP only.

    upload (original kept) → extract (document id) → save the reviewed reading
    → bridge (two purchases + one that fails) → review the drafts → post
    → trial balance → reverse → bridge again (changes nothing)

The reader is conftest's ``_FakeExtractor`` returning raw pre-classify
readings, so the real ``classify()`` runs in the (inline) extraction job. It misreads the
first invoice's supplier and taxable value: a bridge that used the extracted
reading instead of the reviewed one would still make *balanced* drafts, and only
the exact figures below would catch it. (``test_engine_end_to_end.py`` is the
same path through the services.)
"""
from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import text

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain.validate import gstin_checksum
from app.services import document_storage
from conftest import after_extraction, _FakeExtractor
from shared.models import Invoice, LineItem
from test_accounting_api import _create_fy, _signin
from test_bridge_route import CLASH
from test_engine_rls_isolation import TENANT_TABLES

_PDF = b"%PDF-1.4 three supplier invoices, scanned together"
_REVERSAL_DATE = "2026-05-02"


def _gstin(first14):
    return first14 + gstin_checksum(first14)


# Company in Maharashtra (27): supplier 27 is intra-state, 29 inter-state.
_COMPANY_GSTIN = _gstin("27AAAAA0000A1Z")


def _printed(party, gstin, number, day, taxable, rate, total):
    return Invoice(
        direction="purchase", party_name=party, party_gstin=gstin,
        invoice_number=number, invoice_date=day, invoice_total=total,
        items=[LineItem(description="Widget", hsn_sac="9983", quantity=1, unit="Nos",
                        rate=taxable, taxable_value=taxable, amount=taxable,
                        gst_rate=rate)],
        taxable_total=taxable)


class _ThreeInvoices(_FakeExtractor):
    """One file holding three purchases. The first is misread; the third names
    its supplier like a system ledger, so it can never be booked."""

    def extract(self, file_bytes, filename):
        return [
            _printed("Acme Suppl1es", _gstin("27CCCCC0000C1Z"), "P-1",
                     "2026-04-10", 1005.50, 18.0, 1181.0),
            _printed("Zenith Traders", _gstin("29DDDDD0000D1Z"), "P-2",
                     "2026-04-12", 2000.0, 5.0, 2100.0),
            _printed(CLASH, _gstin("27EEEEE0000E1Z"), "P-3",
                     "2026-04-15", 500.0, 12.0, 560.0)]


# {ledger name: (debit, credit)}. Invoice 1: CGST + SGST on 1000.55, with a
# printed whole-rupee total, so a real Round Off line. Invoice 2: IGST.
_FIRST = {
    "Purchase GST 18%": ("1000.55", "0.00"),
    "Input CGST": ("90.05", "0.00"),
    "Input SGST": ("90.05", "0.00"),
    "Round Off": ("0.35", "0.00"),
    "Acme Supplies": ("0.00", "1181.00"),
}
_SECOND = {
    "Purchase GST 5%": ("2000.00", "0.00"),
    "Input IGST": ("100.00", "0.00"),
    "Zenith Traders": ("0.00", "2100.00"),
}


def _ok(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()


def _ledger_names(client):
    return {x["id"]: x["name"]
            for x in _ok(client.get("/api/v1/ledgers"))["ledgers"]}


def _figures(client, lines):
    """{ledger name: (debit, credit)} for voucher lines, one line per ledger."""
    names = _ledger_names(client)
    out = {names[ln["ledger_id"]]: (ln["debit"], ln["credit"])
           for ln in lines}
    assert len(out) == len(lines), "a ledger appears on two lines"
    return out


def _assert_trial_balance(client, fy_id, expected, total, as_of=None):
    params = {"fy_id": fy_id, **({"as_of": as_of} if as_of else {})}
    tb = _ok(client.get("/api/v1/trial-balance",
                        params=params))["trial_balance"]
    assert {ln["name"]: (ln["debit"], ln["credit"])
            for ln in tb["lines"]} == expected
    assert tb["balanced"] is True
    assert tb["total_debit"] == tb["total_credit"] == total


def _vouchers(client, status=None):
    params = {"status": status} if status else None
    return _ok(client.get("/api/v1/vouchers", params=params))["vouchers"]


def _books(engine, org_id, company_id):
    """Every tenant row of the company (``updated_at`` aside)."""
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org_id, company_id)
        return {table: s.execute(text(
            f"SELECT to_jsonb(t) - 'updated_at' FROM {table} t "
            f"WHERE company_id = :c ORDER BY t.id"),
            {"c": company_id}).scalars().all() for table in TENANT_TABLES}


def test_upload_review_bridge_post_trial_balance_reverse_over_the_api(
        client, engine):
    _signin(client, "admin", "admin@x.com")
    org_id = _ok(client.post("/api/v1/orgs",
                             json={"name": "Firm"}), 201)["org"]["id"]
    company_id = _ok(client.post(
        f"/api/v1/orgs/{org_id}/companies",
        json={"name": "Co A", "gstin": _COMPANY_GSTIN}), 201)["company"]["id"]
    fy = _create_fy(client)
    client.app.dependency_overrides[deps.get_extractor] = _ThreeInvoices

    # --- upload + extract: the response names the document -------------------
    upload = {"files": ("scan.pdf", _PDF, "application/pdf")}
    [entry] = after_extraction(client,
                               client.post("/api/v1/extract", files=upload))
    doc_id = entry["id"]
    assert (entry["status"], entry["duplicate"]) == ("extracted", False)
    assert [i["invoice_number"] for i in entry["invoices"]] == [
        "P-1", "P-2", "P-3"]
    # classify() ran: the (still wrong) reading already carries a journal
    assert entry["invoices"][0]["party_name"] == "Acme Suppl1es"
    assert all(i["journal"] for i in entry["invoices"])

    # --- the original is retained and reachable through its row --------------
    sha = hashlib.sha256(_PDF).hexdigest()
    org, company = uuid.UUID(org_id), uuid.UUID(company_id)
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        docs = repo.SqlDocumentRepo(s)
        row = docs.get(uuid.UUID(doc_id))
        assert row.storage_ref.endswith(f"/{doc_id}.pdf")
        stored = deps.get_blob_storage().get(
            row.storage_ref, org_id=org, company_id=company)
        assert document_storage.read_original(
            docs, deps.get_blob_storage(), row.id,
            org_id=org, company_id=company) == stored
    assert hashlib.sha256(stored).hexdigest() == sha == row.content_sha256
    assert (row.byte_size, row.content_type) == (len(_PDF), "application/pdf")

    # --- review: correct the misread invoice and persist it ------------------
    reviewed = _ok(client.put(
        f"/api/v1/documents/{doc_id}/extraction", json={"invoices": [
            # invoice_total too: extraction replaced the printed 1181.00 with
            # the total of the misread lines (classify's reconcile step)
            {"party_name": "Acme Supplies", "taxable_total": 1000.55,
             "invoice_total": 1181.0,
             "items": [{"description": "Widget", "hsn_sac": "9983", "quantity": 1, "unit": "Nos",
                        "rate": 1000.55, "taxable_value": 1000.55,
                        "amount": 1000.55, "gst_rate": 18}]},
            {}, {}]}))
    assert reviewed["status"] == "reviewed" and reviewed["vouchers"] == []
    saved = _ok(client.get(f"/api/v1/documents/{doc_id}"))["extraction"]
    assert saved["invoices"][0]["party_name"] == "Acme Supplies"
    assert saved["invoices"][0]["items"][0]["taxable_value"] == 1000.55
    assert _vouchers(client) == []           # saving a review books nothing

    # --- stage 6: bridge. Two drafts, one isolated failure -------------------
    items = _ok(client.post(f"/api/v1/documents/{doc_id}/bridge"))["items"]
    assert [(i["invoice_index"], i["status"], i["voucher_status"],
             i["error_code"]) for i in items] == [
        (0, "created", "draft", None),
        (1, "created", "draft", None),
        (2, "error", None, "UNRESOLVED_NAME")]
    first_id, second_id = items[0]["voucher_id"], items[1]["voucher_id"]
    # the failed invoice left no ledger behind
    names = set(_ledger_names(client).values())
    assert "Purchase GST 12%" not in names and "Acme Suppl1es" not in names
    assert {"Acme Supplies", "Zenith Traders"} <= names

    # --- stage 7: review the drafts — exact lines, no ledger effect ----------
    drafts = {v["id"]: v for v in _vouchers(client, "draft")}
    assert set(drafts) == {first_id, second_id}
    for voucher_id, key, day, expected in (
            (first_id, 0, "2026-04-10", _FIRST),
            (second_id, 1, "2026-04-12", _SECOND)):
        draft = drafts[voucher_id]
        assert (draft["source"], draft["source_document_id"],
                draft["source_item_key"]) == ("extraction", doc_id, key)
        assert (draft["date"], draft["number"], draft["fy_id"]) == (
            day, None, fy)
        assert _figures(client, draft["lines"]) == expected
    _assert_trial_balance(client, fy, {}, "0.00")
    detail = _ok(client.get(f"/api/v1/documents/{doc_id}"))
    assert detail["status"] == "partially_bridged"
    assert [(v["id"], v["source_item_key"]) for v in sorted(
        detail["vouchers"], key=lambda v: v["source_item_key"])] == [
        (first_id, 0), (second_id, 1)]

    # --- stages 8→9: post ----------------------------------------------------
    posted = [_ok(client.post(f"/api/v1/vouchers/{v}/post"))["voucher"]
              for v in (first_id, second_id)]
    assert [(v["status"], v["number"]) for v in posted] == [
        ("posted", "P0001"), ("posted", "P0002")]
    assert [_figures(client, v["lines"]) for v in posted] == [_FIRST, _SECOND]

    # --- stage 10: trial balance ---------------------------------------------
    _assert_trial_balance(client, fy, {**_FIRST, **_SECOND}, "3281.00")

    # --- reverse the first purchase ------------------------------------------
    reversal = _ok(client.post(
        f"/api/v1/vouchers/{first_id}/reverse",
        json={"reversal_date": _REVERSAL_DATE, "reason": "Goods returned"}
    ))["voucher"]
    assert (reversal["status"], reversal["number"], reversal["date"]) == (
        "posted", "P0003", _REVERSAL_DATE)
    assert reversal["reverses_voucher_id"] == first_id
    assert _figures(client, reversal["lines"]) == {
        name: (credit, debit) for name, (debit, credit) in _FIRST.items()}
    original = _ok(client.get(f"/api/v1/vouchers/{first_id}"))["voucher"]
    assert original["status"] == "posted"
    assert original["reversal_voucher_id"] == reversal["id"]

    _assert_trial_balance(client, fy, _SECOND, "2100.00")
    _assert_trial_balance(client, fy, {**_FIRST, **_SECOND}, "3281.00",
                          as_of="2026-05-01")
    supplier = next(k for k, v in _ledger_names(client).items()
                    if v == "Acme Supplies")
    view = _ok(client.get(f"/api/v1/ledgers/{supplier}/entries",
                          params={"fy_id": fy}))["ledger"]
    assert [(e["debit"], e["credit"]) for e in view["entries"]] == [
        ("0.00", "1181.00"), ("1181.00", "0.00")]
    assert view["net"] == "0.00"

    # --- bridging again, or sending the file again, changes nothing ----------
    before = _books(engine, org_id, company_id)
    # not an empty comparison (this flow books no stock — plan 0012/0015 tables)
    assert all(before[t] for t in TENANT_TABLES
               if t not in ("stock_items", "voucher_item_lines",
                            "stock_entries", "stock_item_mappings",
                            "stock_groups")
               and not t.startswith("gst_recon_"))
    again = _ok(client.post(f"/api/v1/documents/{doc_id}/bridge"))["items"]
    assert [(i["status"], i["voucher_id"], i["voucher_status"],
             i["error_code"]) for i in again] == [
        ("existing", first_id, "posted", None),
        ("existing", second_id, "posted", None),
        ("error", None, None, "UNRESOLVED_NAME")]
    [repeat] = _ok(client.post("/api/v1/extract", files=upload),
                   202)["documents"]
    assert (repeat["id"], repeat["duplicate"], repeat["status"]) == (
        doc_id, True, "partially_bridged")
    assert _books(engine, org_id, company_id) == before
    assert len([p for p in client.blob_root.rglob("*") if p.is_file()]) == 1
    _assert_trial_balance(client, fy, _SECOND, "2100.00")
