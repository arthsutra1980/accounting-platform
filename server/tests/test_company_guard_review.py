"""Plan 0015 A5/A6 (ADR-0034) — a reviewer's sale/purchase choice survives
edits and unblocks the bridge; the other-company hint. Postgres."""
from __future__ import annotations

import uuid

import pytest

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory
from shared.models import Invoice, LineItem
from test_accounting_api import _new_client, _signin
from test_bridge_route import (GSTIN_A, _bridge, _document, _drafts,
                               _org_two_companies, env)  # noqa: F401

NARSINGH = "21AAAHN9743B1ZL"          # the seller on the client's sample
YB = "21AAACY2140C1Z5"                # its buyer
CODE = "COMPANY_NOT_ON_INVOICE"


def _foreign_invoice() -> Invoice:
    """What the readers make of someone else's bill uploaded into company A."""
    return Invoice(
        source_file="inv.pdf", direction="unknown",
        printed_gstins=[NARSINGH, YB], party_gstin=NARSINGH,
        party_name="Narsingh Prasad", invoice_number="S-1",
        invoice_date="2026-04-10",
        items=[LineItem(description="Widget", hsn_sac="9983", quantity=1,
                        unit="Nos", rate=100.0, amount=100.0,
                        taxable_value=100.0, gst_rate=18.0)],
        taxable_total=100.0)


def _stored(client, doc):
    body = client.get(f"/api/v1/documents/{doc}").json()
    return body["extraction"]["invoices"][0]


def _put(client, doc, **edit):
    r = client.put(f"/api/v1/documents/{doc}/extraction",
                   json={"invoices": [edit]})
    assert r.status_code == 200, r.text
    return r.json()["extraction"]["invoices"][0]


def _severity(invoice):
    return [e["severity"] for e in invoice["exceptions"] if e["code"] == CODE]


def test_an_unresolved_invoice_is_refused_by_the_bridge(client, env):
    doc = _document(client, _foreign_invoice())
    assert _severity(_stored(client, doc)) == ["error"]
    r = _bridge(client, doc)
    assert r.status_code == 422, r.text
    [item] = r.json()["detail"]["items"]
    assert item["error_code"] == "NOT_BRIDGEABLE" and CODE in item["message"]
    assert _drafts(client) == []


def test_a_reviewers_choice_survives_later_edits_and_books(client, env):
    doc = _document(client, _foreign_invoice())
    saved = _put(client, doc, direction="purchase")
    assert (saved["direction"], saved["direction_source"]) == (
        "purchase", "reviewer")
    assert _severity(saved) == ["warning"]

    # a later unrelated edit, echoing the whole reading back
    saved = _put(client, doc, **{**saved, "invoice_number": "S-2"})
    assert (saved["direction_source"], _severity(saved)) == (
        "reviewer", ["warning"])

    r = _bridge(client, doc)
    assert r.status_code == 200, r.text
    [item] = r.json()["items"]
    assert item["status"] == "created", item
    [draft] = _drafts(client)
    types = client.get("/api/v1/voucher-types").json()["voucher_types"]
    assert next(t["code"] for t in types
                if t["id"] == draft["voucher_type_id"]) == "PURCHASE"


def test_back_to_unknown_blocks_again(client, env):
    doc = _document(client, _foreign_invoice())
    _put(client, doc, direction="sale")
    saved = _put(client, doc, direction="unknown")
    assert (saved["direction_source"], _severity(saved)) == ("gstin", ["error"])


@pytest.mark.parametrize("edit", [
    {"direction_source": "reviewer"},
    {"printed_gstins": []},
    {"printed_gstins": [GSTIN_A]},
])
def test_the_client_cannot_lift_the_guard_directly(client, env, edit):
    doc = _document(client, _foreign_invoice())
    saved = _put(client, doc, **edit)
    assert saved["printed_gstins"] == [NARSINGH, YB]
    assert (saved["direction_source"], _severity(saved)) == ("gstin", ["error"])


# --- A6: "this looks like another company's invoice" -------------------------
def _add_company(client, env, name, gstin):
    r = client.post(f"/api/v1/orgs/{env['org']}/companies",
                    json={"name": name, "gstin": gstin})
    assert r.status_code in (200, 201), r.text
    client.post("/api/v1/session/active-company", json={"company_id": env["a"]})
    return r.json()["company"]["id"]


def _shown(client, doc):
    [invoice] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    return invoice


def test_no_other_company_holds_a_printed_gstin(client, env):
    doc = _document(client, _foreign_invoice())
    assert _shown(client, doc)["matching_company"] is None


def test_the_company_the_invoice_belongs_to_is_named(client, env):
    doc = _document(client, _foreign_invoice())
    theirs = _add_company(client, env, "Narsingh Prasad", NARSINGH)
    expected = {"id": theirs, "name": "Narsingh Prasad"}
    assert _shown(client, doc)["matching_company"] == expected
    # it stays on the warning, and on the save response
    r = client.put(f"/api/v1/documents/{doc}/extraction",
                   json={"invoices": [{"direction": "purchase"}]})
    assert r.json()["invoices"][0]["matching_company"] == expected


def test_an_unflagged_invoice_has_no_hint_field(client, env):
    doc = _document(client, _foreign_invoice().model_copy(
        update={"printed_gstins": [GSTIN_A, NARSINGH]}))
    _add_company(client, env, "Narsingh Prasad", NARSINGH)
    assert "matching_company" not in _shown(client, doc)


def test_a_company_the_user_cannot_open_is_named_without_its_id(client, engine,
                                                                env):
    doc = _document(client, _foreign_invoice())
    _add_company(client, env, "Narsingh Prasad", NARSINGH)
    worker = _new_client(client)
    _signin(worker, "worker", "worker@x.com")
    with make_session_factory(engine)() as s, s.begin():
        user = repo.SqlUserRepo(s).get_by_email("worker@x.com")
        repo.SqlMembershipRepo(s).create(
            user_id=user.id, org_id=uuid.UUID(env["org"]),
            company_id=uuid.UUID(env["a"]), role="accountant")
    worker.post("/api/v1/session/active-org", json={"org_id": env["org"]})
    r = worker.post("/api/v1/session/active-company",
                    json={"company_id": env["a"]})
    assert r.status_code == 200, r.text
    assert _shown(worker, doc)["matching_company"] == {
        "id": None, "name": "Narsingh Prasad"}
