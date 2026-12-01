"""Plan 0011 V1 follow-up: the Sundry Debtors / Sundry Creditors control ledgers
are never accepted as the party of a manual entry (posting there would skip the
party's balance and GSTIN). Real party ledgers keep working."""
from __future__ import annotations

import pytest

from test_accounting_api import _create_fy, _org_company


def _ledgers(client):
    return {x["name"]: x for x in client.get("/api/v1/ledgers").json()["ledgers"]}


@pytest.fixture()
def books(client):
    _org_company(client)
    fy = _create_fy(client)
    for body in ({"kind": "customer", "name": "Acme", "state_code": "29"},
                 {"kind": "supplier", "name": "Nova", "state_code": "27"},
                 {"kind": "bank", "name": "HDFC"}):
        assert client.post("/api/v1/ledgers", json=body).status_code == 201
    return fy, _ledgers(client)


def _bodies(fy, party_id, bank_id):
    return {
        "sales": {"type": "sales", "fy_id": fy, "date": "2026-04-30",
                  "party_ledger_id": party_id, "taxable_value": "100.00",
                  "gst_rate": "18", "place_of_supply": "auto"},
        "purchase": {"type": "purchase", "fy_id": fy, "date": "2026-04-30",
                     "party_ledger_id": party_id, "taxable_value": "100.00",
                     "gst_rate": "18", "place_of_supply": "auto"},
        "receipt": {"type": "receipt", "fy_id": fy, "date": "2026-04-30",
                    "party_ledger_id": party_id, "amount": "100.00",
                    "cash_bank_ledger_id": bank_id},
        "payment": {"type": "payment", "fy_id": fy, "date": "2026-04-30",
                    "party_ledger_id": party_id, "amount": "100.00",
                    "cash_bank_ledger_id": bank_id, "pay_to": "party"},
    }


@pytest.mark.parametrize("etype,control", [
    ("sales", "Sundry Debtors"), ("receipt", "Sundry Debtors"),
    ("purchase", "Sundry Creditors"), ("payment", "Sundry Creditors")])
def test_control_ledger_is_refused_as_party(client, books, etype, control):
    fy, led = books
    body = _bodies(fy, led[control]["id"], led["HDFC"]["id"])[etype]
    for route in ("/api/v1/entries/preview", "/api/v1/entries"):
        r = client.post(route, json=body)
        assert r.status_code == 422, (route, r.text)
        assert r.json()["detail"] == (
            f"party_ledger_id must be a party ledger ('{control}' is a "
            f"control ledger; pick a party)")


@pytest.mark.parametrize("etype,party", [
    ("sales", "Acme"), ("receipt", "Acme"),
    ("purchase", "Nova"), ("payment", "Nova")])
def test_real_party_still_works(client, books, etype, party):
    fy, led = books
    body = _bodies(fy, led[party]["id"], led["HDFC"]["id"])[etype]
    assert client.post("/api/v1/entries/preview", json=body).status_code == 200
