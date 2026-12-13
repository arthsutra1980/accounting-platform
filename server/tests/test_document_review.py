"""Plan 0005 D1.0.3 / D1.0.4 — saving the reviewed reading, the status machine,
and the document's linked vouchers."""
from __future__ import annotations

import uuid

import pytest

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import document_status as ds
from app.domain.classify import CLASSIFIER_VERSION
from app.services.extraction import EXTRACTION_SCHEMA_VERSION
from conftest import after_extraction
from test_accounting_api import (_balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code, _new_client,
                                 _signin)
from test_documents import _org_two_companies, _upload


@pytest.fixture()
def doc(client):
    org_id, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    uploaded = after_extraction(client, _upload(client))[0]
    return {"org": org_id, "a": a, "b": b, "id": uploaded["id"],
            "invoice": uploaded["invoices"][0]}


def _put(client, doc_id, *invoices):
    return client.put(f"/api/v1/documents/{doc_id}/extraction",
                      json={"invoices": list(invoices)})


def _get(client, doc_id):
    return client.get(f"/api/v1/documents/{doc_id}").json()


def _set(engine, doc, **changes):
    """Force a document's stored fields (states no route produces yet)."""
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, doc["org"], doc["a"])
        docs = repo.SqlDocumentRepo(s)
        row = docs.get(uuid.UUID(doc["id"]))
        docs.update_extraction(
            row.id,
            extraction_json=changes.get("extraction_json", row.extraction_json),
            status=changes.get("status", row.status))


def test_extraction_is_version_stamped(client, doc):
    stored = _get(client, doc["id"])["extraction"]
    assert stored["schema_version"] == EXTRACTION_SCHEMA_VERSION
    assert stored["classifier_version"] == CLASSIFIER_VERSION
    assert len(stored["invoices"]) == 1


def test_corrections_persist_and_the_server_rebuilds_the_journal(client, doc):
    forged = [{"ledger": "Drawings", "debit": 999999.0}]
    sent = {**doc["invoice"],              # a client echoing the whole invoice
            "party_name": "Corrected Seller", "invoice_date": "2026-05-02",
            "invoice_number": "INV-1-FIXED",
            "items": [{**doc["invoice"]["items"][0], "taxable_value": 200.0,
                       "amount": 200.0, "ledger": "Drawings"}],
            "invoice_total": 236.0, "journal": forged,
            "tax": {"cgst": 5000.0}, "source_file": "forged.pdf",
            "raw_text": "forged", "exceptions": [], "itc_eligible": True,
            "accounting_classification": "Drawings"}
    r = _put(client, doc["id"], sent)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "reviewed"

    body = _get(client, doc["id"])
    inv = body["extraction"]["invoices"][0]
    assert body["status"] == "reviewed"
    assert inv["party_name"] == "Corrected Seller"
    assert inv["invoice_number"] == "INV-1-FIXED"
    assert (inv["invoice_date"], inv["invoice_date_display"]) == (
        "2026-05-02", "02-May-2026")
    assert inv["source_file"] == "inv.pdf" and inv["raw_text"] == ""
    assert "Drawings" not in str(inv)
    dr = {line["ledger"]: line["debit"] for line in inv["journal"] if line["debit"]}
    cr = {line["ledger"]: line["credit"] for line in inv["journal"] if line["credit"]}
    assert dr[inv["accounting_classification"]] == 200.0
    assert sum(dr.values()) == pytest.approx(236.0)
    assert cr == {"Corrected Seller": 236.0}
    assert body["extraction"]["schema_version"] == EXTRACTION_SCHEMA_VERSION


def test_omitted_fields_are_left_as_stored_and_review_repeats(client, doc):
    assert _put(client, doc["id"], {"party_name": "Renamed"}).status_code == 200
    r = _put(client, doc["id"], {"invoice_number": "N-2", "party_name": None})
    inv = r.json()["extraction"]["invoices"][0]
    assert r.json()["status"] == "reviewed"
    assert (inv["party_name"], inv["invoice_number"]) == ("Renamed", "N-2")
    assert inv["invoice_date"] == "2026-04-10" and len(inv["items"]) == 1


def test_inferred_place_of_supply_follows_a_corrected_party(client, doc):
    """On a sale POS is inferred from the buyer's state, so correcting the
    buyer's GSTIN must re-infer it rather than keep the stale one."""
    first = _put(client, doc["id"], {"direction": "sale"})
    inv = first.json()["extraction"]["invoices"][0]
    # POS was inferred while the document was a purchase → re-inferred for sale
    assert inv["place_of_supply_code"] == "07"
    r = _put(client, doc["id"], {"party_gstin": "29AAAAA0000A1Z5"})
    inv = r.json()["extraction"]["invoices"][0]
    assert inv["place_of_supply_code"] == "29"
    # an explicit correction wins over inference
    r = _put(client, doc["id"], {"place_of_supply_code": "33"})
    inv = r.json()["extraction"]["invoices"][0]
    assert (inv["place_of_supply_code"], inv["place_of_supply"]) == (
        "33", "Tamil Nadu")


@pytest.mark.parametrize("count", [0, 2])
def test_invoice_count_must_match_so_positions_stay_stable(client, doc, count):
    before = _get(client, doc["id"])
    r = _put(client, doc["id"], *([{}] * count))
    assert r.status_code == 422, r.text
    assert _get(client, doc["id"]) == before


@pytest.mark.parametrize("body", [
    b'{"invoices":[{"invoice_total": NaN}]}',
    b'{"invoices":[{"party_name": Infinity}]}',
    b'{"invoices":[{"items":[{"taxable_value": -Infinity}]}]}'])
def test_non_finite_amounts_are_refused(client, doc, body):
    before = _get(client, doc["id"])
    r = client.put(f"/api/v1/documents/{doc['id']}/extraction", content=body,
                   headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text
    assert _get(client, doc["id"]) == before


@pytest.mark.parametrize("status", ["failed", "uploaded"])
def test_unreviewable_status_is_409(client, engine, doc, status):
    _set(engine, doc, status=status)
    assert _put(client, doc["id"], {}).status_code == 409
    assert _get(client, doc["id"])["status"] == status


@pytest.mark.parametrize("status", ["partially_bridged", "bridged"])
def test_review_never_regresses_a_bridged_status(client, engine, doc, status):
    _set(engine, doc, status=status)
    r = _put(client, doc["id"], {"party_name": "Fixed"})
    assert r.status_code == 200 and r.json()["status"] == status


def test_legacy_unversioned_reading_can_be_reviewed(client, engine, doc):
    _set(engine, doc, extraction_json={"invoices": [doc["invoice"]]})
    r = _put(client, doc["id"], {})
    assert r.json()["extraction"]["classifier_version"] == CLASSIFIER_VERSION


def test_gstr2a_document_is_not_reviewable(client, engine, doc):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, doc["org"], doc["a"])
        other = repo.SqlDocumentRepo(s).create(
            org_id=uuid.UUID(doc["org"]), company_id=uuid.UUID(doc["a"]),
            filename="2a.xlsx", kind="gstr2a", status="extracted")
    assert _put(client, str(other.id)).status_code == 422


def test_review_is_tenant_scoped_and_needs_write_permission(client, doc):
    client.post("/api/v1/session/active-company", json={"company_id": doc["b"]})
    assert _put(client, doc["id"], {}).status_code == 404
    client.post("/api/v1/session/active-company", json={"company_id": doc["a"]})

    client.post(f"/api/v1/orgs/{doc['org']}/invitations",
                json={"email": "audit@x.com",
                      "grants": [{"company_id": doc["a"], "role": "auditor"}]})
    auditor = _new_client(client)
    _signin(auditor, "aud", "audit@x.com")
    assert auditor.get(f"/api/v1/documents/{doc['id']}").status_code == 200
    assert _put(auditor, doc["id"], {}).status_code == 403


def test_document_lists_its_vouchers(client, doc):
    assert _get(client, doc["id"])["vouchers"] == []
    fy = _create_fy(client)
    base = _balanced_draft_body(fy, _journal_type(client),
                                _ledgers_by_code(client))
    linked = {**base, "source": "extraction", "source_document_id": doc["id"]}
    for key in (1, 0):
        r = client.post("/api/v1/vouchers",
                        json={**linked, "source_item_key": key})
        assert r.status_code == 201, r.text
    first = r.json()["voucher"]["id"]
    client.post(f"/api/v1/vouchers/{first}/post")
    client.post("/api/v1/vouchers", json=base)            # unrelated manual

    rows = _get(client, doc["id"])["vouchers"]
    assert [(v["source_item_key"], v["status"]) for v in rows] == [
        (0, "posted"), (1, "draft")]
    assert rows[0]["id"] == first and rows[0]["number"] == "J0001"


def test_manual_route_enforces_the_item_key_rule(client, doc):
    fy = _create_fy(client)
    base = _balanced_draft_body(fy, _journal_type(client),
                                _ledgers_by_code(client))
    for bad in ({"source": "extraction"}, {"source_item_key": 0},
                {"source": "extraction", "source_item_key": -1}):
        r = client.post("/api/v1/vouchers", json={**base, **bad})
        assert r.status_code == 422, (bad, r.text)


def test_dates_outside_the_fy_are_422_on_every_route(client, doc):
    fy = _create_fy(client)
    base = _balanced_draft_body(fy, _journal_type(client),
                                _ledgers_by_code(client))
    r = client.post("/api/v1/vouchers", json={**base, "date": "2027-04-01"})
    assert r.status_code == 422 and "outside financial year" in r.text
    vid = client.post("/api/v1/vouchers", json=base).json()["voucher"]["id"]
    assert client.put(f"/api/v1/vouchers/{vid}",
                      json={"date": "2026-03-31"}).status_code == 422
    client.post(f"/api/v1/vouchers/{vid}/post")
    r = client.post(f"/api/v1/vouchers/{vid}/reverse",
                    json={"reversal_date": "2027-04-01", "reason": "x"})
    assert r.status_code == 422, r.text


def test_status_machine_is_explicit_and_never_goes_backwards():
    order = [ds.UPLOADED, ds.QUEUED, ds.PROCESSING, ds.EXTRACTED, ds.REVIEWED,
             ds.PARTIALLY_BRIDGED, ds.BRIDGED]
    for current, allowed in ds.TRANSITIONS.items():
        for target in allowed - {ds.FAILED, ds.REJECTED_DUPLICATE}:
            if (current, target) == (ds.PROCESSING, ds.QUEUED):
                continue                        # the retry / reclaim hand-back
            if current in ds.REQUEUEABLE and target == ds.QUEUED:
                continue                        # a user's re-queue
            if (current, target) == (ds.REJECTED_DUPLICATE, ds.REVIEWED):
                continue                        # "Fix & re-check" (BE4.3)
            assert order.index(target) >= order.index(current)
    assert ds.TRANSITIONS[ds.BRIDGED] == {ds.BRIDGED}
    assert set(ds.ALL) == set(order) | {ds.FAILED, ds.REJECTED_DUPLICATE}
    assert ds.after_review(ds.EXTRACTED) == ds.REVIEWED
    assert ds.after_review(ds.REJECTED_DUPLICATE) == ds.REVIEWED
    for dead in (ds.UPLOADED, ds.FAILED, "nonsense"):
        with pytest.raises(ds.InvalidTransition):
            ds.after_review(dead)


@pytest.mark.parametrize("status", ds.ALL)
def test_every_status_fits_the_column_and_constraint(client, engine, doc,
                                                     status):
    _set(engine, doc, status=status)
    assert _get(client, doc["id"])["status"] == status


def test_changing_direction_keeps_the_printed_round_off(client, engine, doc):
    """D-012: recompute rebuilds ``tax`` from scratch, so the round-off has to
    come back from the printed total (2280 + 205.20 + 205.20 - 0.40)."""
    read = doc["invoice"]
    stored = {**read,
              "items": [{**read["items"][0], "taxable_value": 2280.0,
                         "amount": 2280.0, "quantity": 1.0, "rate": 2280.0,
                         "gst_rate": 18.0}],
              "party_gstin": "27AAAAA0000A1Z5",  # same state: CGST + SGST
              "taxable_total": 2280.0, "invoice_total": 2690.0,
              "tax": {**read["tax"], "cgst": 205.2, "sgst": 205.2,
                      "igst": 0.0, "round_off": -0.4}}
    _set(engine, doc, extraction_json={
        **_get(client, doc["id"])["extraction"], "invoices": [stored]})
    changed = "sale" if read["direction"] != "sale" else "purchase"

    r = _put(client, doc["id"], {"direction": changed})

    assert r.status_code == 200, r.text
    inv = _get(client, doc["id"])["extraction"]["invoices"][0]
    assert inv["direction"] == changed
    assert (inv["taxable_total"], inv["tax"]["cgst"], inv["tax"]["sgst"]) == (
        2280.0, 205.2, 205.2)
    assert inv["tax"]["round_off"] == -0.4
    assert inv["invoice_total"] == 2690.0


def _line(description, quantity, rate, gst_rate):
    value = quantity * rate
    return {"description": description, "quantity": quantity, "rate": rate,
            "gst_rate": gst_rate, "taxable_value": value, "amount": value}


_LINES = [_line("Bolt", 2.0, 500.0, 18.0), _line("Nut", 1.0, 300.0, 5.0),
          _line("Washer", 4.0, 50.0, 12.0)]


def _store_lines(client, engine, doc, lines, total):
    stored = {**doc["invoice"], "items": lines, "invoice_total": total,
              "party_gstin": "27AAAAA0000A1Z5",  # same state: CGST + SGST
              "taxable_total": sum(x["taxable_value"] for x in lines)}
    _set(engine, doc, extraction_json={
        **_get(client, doc["id"])["extraction"], "invoices": [stored]})


@pytest.mark.parametrize("before, after, taxable, half_tax", [
    ([], _LINES, 1500.0, 109.5),                      # OCR read no lines
    (_LINES, [_LINES[0], _LINES[2]], 1200.0, 102.0),  # middle line removed
])
def test_adding_and_removing_lines_replaces_the_list(
        client, engine, doc, before, after, taxable, half_tax):
    total = taxable + 2 * half_tax
    _store_lines(client, engine, doc, before, total)

    r = _put(client, doc["id"], {"items": after})

    assert r.status_code == 200, r.text
    inv = _get(client, doc["id"])["extraction"]["invoices"][0]
    fields = ("description", "quantity", "rate", "gst_rate", "taxable_value")
    assert [[x[f] for f in fields] for x in inv["items"]] == [
        [x[f] for f in fields] for x in after]
    assert inv["taxable_total"] == taxable
    assert (inv["tax"]["cgst"], inv["tax"]["sgst"], inv["tax"]["igst"]) == (
        half_tax, half_tax, 0.0)
    assert inv["invoice_total"] == total
    assert "TOTAL_MISMATCH" not in {e["code"] for e in inv["exceptions"]}
