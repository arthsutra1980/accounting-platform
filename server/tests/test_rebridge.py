"""Plan 0005 D1.3.2 — what bridging a document again does: nothing to a voucher
that exists, a fresh draft where one was deleted, nothing after a cancel."""
from __future__ import annotations

import pytest

from app.adapters.persistence import repositories as repo
from app.services import extraction_bridge as eb
from test_bridge_route import (_document, _items, _reading, _run,
                               _service_setup, _status, _drafts, env)  # noqa: F401


def _voucher(client, voucher_id):
    r = client.get(f"/api/v1/vouchers/{voucher_id}")
    assert r.status_code == 200, r.text
    return r.json()["voucher"]


def _all_vouchers(client):
    return {v["id"]: v for v in
            client.get("/api/v1/vouchers").json()["vouchers"]}


def _post_voucher(client, voucher_id):
    assert client.post(f"/api/v1/vouchers/{voucher_id}/post").status_code == 200


def _cancel(client, voucher_id):
    r = client.post(f"/api/v1/vouchers/{voucher_id}/cancel",
                    json={"reason": "entered in error"})
    assert r.status_code == 200, r.text


def _delete(client, voucher_id):
    assert client.delete(f"/api/v1/vouchers/{voucher_id}").status_code == 200


def _two(client):
    doc = _document(client, _reading("Seller One", number="A"),
                    _reading("Seller Two", number="B"))
    return doc, [i["voucher_id"] for i in _items(client, doc)]


def _summary(items):
    return [(i["status"], i["voucher_id"], i["voucher_status"],
             i["error_code"]) for i in items]


def test_after_posting_one_of_two_nothing_is_made_or_resynced(client, env):
    doc, (posted, draft) = _two(client)
    _post_voucher(client, posted)
    # the reading moves on after posting; the books must not follow it
    r = client.put(f"/api/v1/documents/{doc}/extraction", json={"invoices": [
        {"invoice_date": "2026-06-01",
         "items": [{"description": "Widget", "quantity": 1,
                    "taxable_value": 900, "gst_rate": 18}],
         "invoice_total": 1062}, {}]})
    assert r.status_code == 200, r.text
    before = _all_vouchers(client)

    assert _summary(_items(client, doc)) == [
        ("existing", posted, "posted", None),
        ("existing", draft, "draft", None)]
    assert _all_vouchers(client) == before
    assert _status(client, doc) == "bridged"


def test_a_hand_edited_draft_is_not_clobbered(client, env):
    doc, (edited, _) = _two(client)
    lines = [{"ledger_id": ln["ledger_id"],
              "debit": "555.00" if float(ln["debit"]) else "0",
              "credit": "555.00" if float(ln["credit"]) else "0"}
             for ln in _voucher(client, edited)["lines"]]
    r = client.put(f"/api/v1/vouchers/{edited}", json={
        "lines": lines, "date": "2026-07-07", "narration": "checked by CA"})
    assert r.status_code == 200, r.text
    before = _voucher(client, edited)

    items = _items(client, doc)

    assert (items[0]["status"], items[0]["voucher_id"]) == ("existing", edited)
    assert _voucher(client, edited) == before


def test_a_deleted_draft_is_made_again_from_the_current_reading(client, env):
    doc, (discarded, kept) = _two(client)
    _post_voucher(client, kept)
    _delete(client, discarded)
    r = client.put(f"/api/v1/documents/{doc}/extraction", json={
        "invoices": [{"invoice_date": "2026-05-05"}, {}]})
    assert r.status_code == 200, r.text

    items = _items(client, doc)

    assert [(i["status"], i["voucher_status"]) for i in items] == [
        ("created", "draft"), ("existing", "posted")]
    fresh = items[0]["voucher_id"]
    assert fresh != discarded and items[1]["voucher_id"] == kept
    assert _voucher(client, fresh)["date"] == "2026-05-05"
    assert set(_all_vouchers(client)) == {fresh, kept}
    assert _status(client, doc) == "bridged"
    assert [i["voucher_id"] for i in _items(client, doc)] == [fresh, kept]


def test_a_deleted_draft_can_come_back_in_the_other_direction(client, env):
    doc, (discarded, _) = _two(client)
    old_type = _voucher(client, discarded)["voucher_type_id"]
    _delete(client, discarded)
    r = client.put(f"/api/v1/documents/{doc}/extraction",
                   json={"invoices": [{"direction": "sale"}, {}]})
    assert r.status_code == 200, r.text

    item = _items(client, doc)[0]
    assert item["status"] == "created", item
    assert _voucher(client, item["voucher_id"])["voucher_type_id"] != old_type


@pytest.mark.parametrize("direction", [None, "sale"])
def test_a_cancelled_voucher_is_never_brought_back(client, env, direction):
    doc, (cancelled, other) = _two(client)
    _post_voucher(client, cancelled)
    _cancel(client, cancelled)
    if direction:                      # flipping it must not get round this
        r = client.put(f"/api/v1/documents/{doc}/extraction",
                       json={"invoices": [{"direction": direction}, {}]})
        assert r.status_code == 200, r.text
    before = _all_vouchers(client)

    for _ in range(2):
        items = _items(client, doc)
        assert _summary(items) == [
            ("error", cancelled, "cancelled", "VOUCHER_CANCELLED"),
            ("existing", other, "draft", None)]
        assert "manual voucher" in items[0]["message"]
    assert _all_vouchers(client) == before
    # reached before the cancel, and status never moves backwards
    assert _status(client, doc) == "bridged"


def test_a_cancel_neither_blocks_other_invoices_nor_completes_the_document(
        client, env):
    doc = _document(client, _reading(number="A"), _reading(number=""))
    first = _items(client, doc)[0]["voucher_id"]
    _post_voucher(client, first)
    _cancel(client, first)
    r = client.put(f"/api/v1/documents/{doc}/extraction",
                   json={"invoices": [{}, {"invoice_number": "B"}]})
    assert r.status_code == 200, r.text

    items = _items(client, doc)

    assert [(i["status"], i["error_code"]) for i in items] == [
        ("error", "VOUCHER_CANCELLED"), ("created", None)]
    assert _status(client, doc) == "partially_bridged"


def test_a_document_whose_only_voucher_is_cancelled_answers_per_item(
        client, env):
    doc = _document(client, _reading())
    [made] = _items(client, doc)
    _post_voucher(client, made["voucher_id"])
    _cancel(client, made["voucher_id"])
    [item] = _items(client, doc)                      # 200, not 422
    assert item["error_code"] == "VOUCHER_CANCELLED"


def test_a_reversed_voucher_is_existing_and_posted(client, env):
    doc, (reversed_, _) = _two(client)
    _post_voucher(client, reversed_)
    r = client.post(f"/api/v1/vouchers/{reversed_}/reverse",
                    json={"reason": "unwind", "reversal_date": "2026-04-30"})
    assert r.status_code == 200, r.text
    before = _all_vouchers(client)

    item = _items(client, doc)[0]

    assert (item["status"], item["voucher_id"], item["voucher_status"]) == (
        "existing", reversed_, "posted")
    assert _all_vouchers(client) == before


def test_uploading_the_file_again_cannot_book_it_twice(client, env):
    """D1.3.1 and D1.3.2 together: a repeat upload leads back to the same
    document, whose bridge returns the vouchers it already has."""
    doc, ids = _two(client)
    again = _document(client, _reading(), _reading())
    assert again == doc
    assert [i["voucher_id"] for i in _items(client, again)] == ids
    assert len(_drafts(client)) == 2


def test_the_single_invoice_bridge_refuses_a_cancelled_key(
        db, set_tenant, seed_org_company):
    """``extraction_to_draft`` on its own: its lookup does not hand back a
    cancelled voucher as if it were the draft."""
    org_id, company_id = seed_org_company
    set_tenant(org_id, company_id)
    document = _service_setup(db, org_id, company_id, [_reading()])
    [made] = _run(db, document)
    vouchers = repo.SqlVoucherRepo(db)
    voucher = vouchers.get(made.voucher_id)
    assert vouchers.mark_posted(voucher.id, posted_by=None,
                                posted_at=None) == 1
    assert vouchers.mark_cancelled(voucher.id,
                                   cancelled_by_voucher_id=None) == 1
    from shared.models import Invoice
    invoice = Invoice.model_validate(document.extraction_json["invoices"][0])

    with pytest.raises(eb.SourceVoucherCancelled):
        eb.extraction_to_draft(
            invoice=invoice, org_id=org_id, company_id=company_id,
            fy_id=voucher.fy_id, source_document_id=document.id,
            source_item_key=0, voucher_repo=vouchers,
            voucher_type_repo=repo.SqlVoucherTypeRepo(db),
            ledger_repo=repo.SqlLedgerRepo(db),
            account_group_repo=repo.SqlAccountGroupRepo(db),
            party_repo=repo.SqlPartyRepo(db),
            financial_year_repo=repo.SqlFinancialYearRepo(db))
    assert [v.id for v in vouchers.list_for_company(company_id)] == [voucher.id]
