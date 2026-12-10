"""Plan 0011 BE9 — contract lock for the Masters API (contract_version 1).

Hard-codes the frozen M1–M11 key sets, enums and refusal strings from
``memory/plans/0011-masters.md``. The frontend's TypeScript types are copied
field-for-field from the same contract, so ANY drift here is a contract change:
do not "fix" this test — follow the plan's contract-change procedure instead.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import text

from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.services import masters as ms
from test_accounting_api import GSTIN_B, _new_client, _signin
from test_bridge_route import SELLER_GSTIN, _items, _reading, env  # noqa: F401
from test_ledger_balances import _journal
from test_masters_parties import _document
from test_opening_balances import _books, _lines, _put

CONTRACT_VERSION = 1

M1_CHART_KEYS = {"fy_id", "fy_label", "ledgers", "totals"}
M1_LEDGER_KEYS = {"id", "name", "code", "is_system", "account_group_id",
                  "group_name", "nature", "kind", "party_id", "opening_net",
                  "closing_net", "can_rename", "can_move", "can_delete"}
M1_TOTALS_KEYS = {"opening_debit", "opening_credit", "closing_debit",
                  "closing_credit"}
M2_KEYS = {"fy_id", "customers", "suppliers"}
M2_ROW_KEYS = {"party_id", "ledger_id", "name", "gstin", "state_code",
               "state_name", "pan", "address", "pincode", "registration_type",
               "closing_net", "position", "can_delete",
               "reverse_charge_default"}
POSITIONS = {"owes_us", "advance_received", "we_owe", "advance_paid",
             "settled"}
C1_LEDGER_KEYS = {"id", "account_group_id", "party_id", "name", "code",
                  "is_system", "group_name", "nature", "kind",
                  "reverse_charge_default"}                  # plan 0018 E-C4
M7_KEYS = {"ledger", "fy_id", "fy_label", "from", "to", "opening_net", "rows",
           "total_debit", "total_credit", "closing_net"}
M7_LEDGER_KEYS = {"id", "name", "group_name", "nature", "kind"}
M7_ROW_KEYS = {"date", "voucher_id", "voucher_number", "voucher_type",
               "voucher_status", "particulars", "narration", "debit", "credit",
               "running_net"}
M11_KEYS = {"party_id", "name", "gstin", "name_differs", "gstin_differs"}

MSG = {
    "system": "System ledgers can't be changed",
    "party_edit": "Edit this party from Parties",
    "nominal": ("This ledger is used by the inbox to book invoices and can't "
                "be renamed or moved"),
    "move_used": "This ledger has postings, so it can't move to another group",
    "ledger_in_use": "This ledger is in use, so it can't be deleted",
    "party_delete": "Delete this party from Parties",
    "party_in_use": "This party is in use, so it can't be deleted",
    "no_fy": "This company has no financial year yet",
    "too_many": "Too many entries for one page; choose a shorter date range",
}

GSTIN_K = "29BBBBB0000B1ZP"


def _groups(client):
    return {g["name"]: g["id"] for g in
            client.get("/api/v1/account-groups").json()["account_groups"]}


@pytest.fixture()
def world(client):
    """Company A: opening balances, a used + an unused ledger, two parties."""
    org, co, fy, ids = _books(client)
    assert _put(client, fy, _lines(ids)).status_code == 200
    _journal(client, fy, "2026-05-01", ids["rent"], ids["hdfc"], "100.00")
    g = _groups(client)
    spare = client.post("/api/v1/masters/ledgers", json={
        "name": "Spare", "account_group_id": g["Fixed Assets"]}).json()["ledger"]
    party = client.post("/api/v1/parties", json={
        "party_type": "supplier", "name": "Kaveri", "gstin": GSTIN_K}
        ).json()["party"]
    acme_party = next(x for x in client.get("/api/v1/parties").json()[
        "parties"]["customers"] if x["name"] == "Acme")
    return {"org": org, "company": co, "fy": fy, "ids": ids, "groups": g,
            "spare": spare["id"], "party": party, "acme": acme_party}


def test_service_constants_are_pinned():
    assert set(ms.POSITIONS) == POSITIONS
    assert (ms.MSG_SYSTEM, ms.MSG_PARTY_LEDGER_EDIT, ms.MSG_NOMINAL,
            ms.MSG_MOVE_USED, ms.MSG_LEDGER_IN_USE, ms.MSG_PARTY_LEDGER_DELETE,
            ms.MSG_PARTY_IN_USE) == (
        MSG["system"], MSG["party_edit"], MSG["nominal"], MSG["move_used"],
        MSG["ledger_in_use"], MSG["party_delete"], MSG["party_in_use"])


def test_response_key_sets(client, world):
    ids = world["ids"]
    m1 = client.get("/api/v1/chart-of-accounts").json()
    assert set(m1) == {"chart"} and set(m1["chart"]) == M1_CHART_KEYS
    assert set(m1["chart"]["totals"]) == M1_TOTALS_KEYS
    assert all(set(x) == M1_LEDGER_KEYS for x in m1["chart"]["ledgers"])
    t = m1["chart"]["totals"]
    assert t["opening_debit"] == t["opening_credit"]
    assert t["closing_debit"] == t["closing_credit"]

    m2 = client.get("/api/v1/parties").json()
    assert set(m2) == {"parties"} and set(m2["parties"]) == M2_KEYS
    rows = m2["parties"]["customers"] + m2["parties"]["suppliers"]
    assert rows and all(set(x) == M2_ROW_KEYS for x in rows)
    assert all(x["position"] in POSITIONS for x in rows)

    m3 = client.post("/api/v1/masters/ledgers", json={
        "name": "Desk", "account_group_id": world["groups"]["Fixed Assets"]})
    assert m3.status_code == 201
    assert set(m3.json()) == {"ledger"} and set(m3.json()["ledger"]) == C1_LEDGER_KEYS
    m4 = client.patch(f"/api/v1/masters/ledgers/{m3.json()['ledger']['id']}",
                      json={"name": "Desk 2"})
    assert m4.status_code == 200
    assert set(m4.json()) == {"ledger"} and set(m4.json()["ledger"]) == C1_LEDGER_KEYS

    m5 = client.post("/api/v1/parties", json={
        "party_type": "customer", "name": "Walk-in", "state_code": "27"})
    assert m5.status_code == 201
    assert set(m5.json()) == {"party"} and set(m5.json()["party"]) == M2_ROW_KEYS
    m6 = client.patch(f"/api/v1/parties/{m5.json()['party']['party_id']}",
                      json={"address": "Pune"})
    assert m6.status_code == 200
    assert set(m6.json()) == {"party"} and set(m6.json()["party"]) == M2_ROW_KEYS

    m7 = client.get(f"/api/v1/ledgers/{ids['hdfc']}/statement").json()
    assert set(m7) == {"statement"} and set(m7["statement"]) == M7_KEYS
    assert set(m7["statement"]["ledger"]) == M7_LEDGER_KEYS
    assert m7["statement"]["rows"]
    assert all(set(x) == M7_ROW_KEYS for x in m7["statement"]["rows"])

    assert client.delete(f"/api/v1/masters/ledgers/{world['spare']}"
                         ).status_code == 204
    assert client.delete(f"/api/v1/parties/{m5.json()['party']['party_id']}"
                         ).status_code == 204


def test_m11_matched_party_key_set(client, env):  # noqa: F811
    doc = _document(client, _reading("Seller One"))
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert inv["matched_party"] is None
    _items(client, doc)
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert set(inv["matched_party"]) == M11_KEYS
    assert inv["matched_party"]["gstin"] == SELLER_GSTIN


def test_refusal_strings(client, world, engine):
    ids = world["ids"]

    def patch(lid, body):
        return client.patch(f"/api/v1/masters/ledgers/{lid}", json=body)

    def detail(r, code=409):
        assert r.status_code == code, r.text
        return r.json()["detail"]

    nominal = client.post("/api/v1/masters/ledgers", json={
        "name": "Purchase GST 18%",
        "account_group_id": world["groups"]["Purchase Accounts"]})
    assert detail(nominal) == ("'Purchase GST 18%' is reserved for invoices "
                               "booked from the inbox")
    dup = client.post("/api/v1/masters/ledgers", json={
        "name": "hdfc", "account_group_id": world["groups"]["Fixed Assets"]})
    # the holder is named as stored, and a party is called a party
    assert detail(dup) == "a ledger named 'HDFC' already exists"
    dup_party = client.post("/api/v1/parties", json={
        "party_type": "supplier", "name": "acme", "state_code": "27"})
    assert detail(dup_party) == "a party named 'Acme' already exists"
    assert detail(client.post("/api/v1/masters/ledgers", json={
        "name": "ACME", "account_group_id": world["groups"]["Fixed Assets"]})
    ) == "a party named 'Acme' already exists"

    assert detail(patch(ids["cash"], {"name": "x"})) == MSG["system"]
    assert detail(patch(ids["acme"], {"name": "x"})) == MSG["party_edit"]
    assert detail(patch(ids["hdfc"], {
        "account_group_id": world["groups"]["Investments"]})) == MSG["move_used"]
    assert detail(client.delete(f"/api/v1/masters/ledgers/{ids['cash']}")
                  ) == MSG["system"]
    assert detail(client.delete(f"/api/v1/masters/ledgers/{ids['acme']}")
                  ) == MSG["party_delete"]
    assert detail(client.delete(f"/api/v1/masters/ledgers/{ids['hdfc']}")
                  ) == MSG["ledger_in_use"]
    assert detail(client.delete(f"/api/v1/parties/{world['acme']['party_id']}")
                  ) == MSG["party_in_use"]
    taken = client.post("/api/v1/parties", json={
        "party_type": "customer", "name": "Other", "gstin": GSTIN_K})
    assert detail(taken) == f"GSTIN {GSTIN_K} is already used by 'Kaveri'"

    def nominal_ledger(s):
        gid = s.execute(text("SELECT id FROM account_groups WHERE name = "
                             "'Purchase Accounts'")).scalar_one()
        return str(s.execute(text(
            "INSERT INTO ledgers (org_id, company_id, account_group_id, name) "
            "VALUES (:o, :c, :g, 'Sales GST 5%') RETURNING id"),
            {"o": world["org"], "c": world["company"], "g": gid}).scalar_one())
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, world["org"], world["company"])
        nom = nominal_ledger(s)
    assert detail(patch(nom, {"name": "x"})) == MSG["nominal"]

    r = client.get(f"/api/v1/ledgers/{ids['hdfc']}/statement",
                   params={"from": "2027-04-01"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_no_fy_message(client, engine, world):
    # A's books have entries; strip the FY of a brand-new company instead
    client.post(f"/api/v1/orgs/{world['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    me = client.get("/api/v1/auth/me").json()
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, world["org"], me["active_company_id"])
        s.execute(text("DELETE FROM financial_periods"))
        s.execute(text("DELETE FROM financial_years"))
    for path in ("chart-of-accounts", "parties",
                 f"ledgers/{world['ids']['hdfc']}/statement"):
        r = client.get(f"/api/v1/{path}")
        if path.startswith("ledgers/"):
            assert r.status_code == 404           # A's ledger, B is active
        else:
            assert (r.status_code, r.json()["detail"]) == (409, MSG["no_fy"])


@pytest.mark.parametrize("method,path,body", [
    ("POST", "masters/ledgers", {"name": "X", "account_group_id": "{grp}",
                                 "kind": "bank"}),
    ("PATCH", "masters/ledgers/{spare}", {"name": "X", "code": "Y"}),
    ("POST", "parties", {"party_type": "customer", "name": "X",
                         "state_code": "27", "email": "a@b.c"}),
    ("PATCH", "parties/{party}", {"name": "X", "phone": "1"}),
    ("POST", "masters/ledgers", {"name": ["X"], "account_group_id": "{grp}"}),
    ("PATCH", "masters/ledgers/{spare}", {"name": 1}),
    ("POST", "parties", {"party_type": "customer", "name": True}),
    ("PATCH", "parties/{party}", {"address": {"a": 1}}),
])
def test_unknown_keys_and_non_strings_are_422(client, world, method, path,
                                              body):
    fill = {"grp": world["groups"]["Fixed Assets"], "spare": world["spare"],
            "party": world["party"]["party_id"]}
    body = {k: v.format(**fill) if isinstance(v, str) else v
            for k, v in body.items()}
    r = client.request(method, f"/api/v1/{path.format(**fill)}", json=body)
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str)


# --- role matrix over M1–M9 ------------------------------------------------------
_WRITE = {"accountant", "business_owner", "finance_manager", "ca_professional"}


@pytest.mark.parametrize("role", ["accountant", "data_entry_operator",
                                  "auditor", "business_owner",
                                  "finance_manager", "ca_professional"])
def test_role_matrix(client, world, role):
    client.post(f"/api/v1/orgs/{world['org']}/invitations",
                json={"email": "w@x.com",
                      "grants": [{"company_id": world["company"], "role": role}]})
    w = _new_client(client)
    _signin(w, "w", "w@x.com")
    can = role in _WRITE
    ids, g = world["ids"], world["groups"]

    assert w.get("/api/v1/chart-of-accounts").status_code == 200
    assert w.get("/api/v1/parties").status_code == 200
    assert w.get(f"/api/v1/ledgers/{ids['hdfc']}/statement").status_code == 200

    m3 = w.post("/api/v1/masters/ledgers",
                json={"name": "Chair", "account_group_id": g["Fixed Assets"]})
    assert m3.status_code == (201 if can else 403)
    m4 = w.patch(f"/api/v1/masters/ledgers/{world['spare']}",
                 json={"name": "Spare 2"})
    assert m4.status_code == (200 if can else 403)
    m5 = w.post("/api/v1/parties", json={
        "party_type": "customer", "name": "New Co", "state_code": "27"})
    assert m5.status_code == (201 if can else 403)
    m6 = w.patch(f"/api/v1/parties/{world['party']['party_id']}",
                 json={"address": "Mysuru"})
    assert m6.status_code == (200 if can else 403)
    m8 = w.delete(f"/api/v1/masters/ledgers/{world['spare']}")
    assert m8.status_code == (204 if can else 403)
    m9 = w.delete(f"/api/v1/parties/{world['party']['party_id']}")
    assert m9.status_code == (204 if can else 403)


# --- foreign ids → 404, nothing changes -----------------------------------------
_FOREIGN_PROBES = {
    "chart-fy": ("GET", "chart-of-accounts?fy_id={fy}", None),
    "parties-fy": ("GET", "parties?fy_id={fy}", None),
    "statement": ("GET", "ledgers/{spare}/statement", None),
    "statement-fy": ("GET", "ledgers/{own}/statement?fy_id={fy}", None),
    "patch-ledger": ("PATCH", "masters/ledgers/{spare}", {"name": "Hijack"}),
    "delete-ledger": ("DELETE", "masters/ledgers/{spare}", None),
    "patch-party": ("PATCH", "parties/{party}", {"name": "Hijack"}),
    "delete-party": ("DELETE", "parties/{party}", None),
    "create-in-group": ("POST", "masters/ledgers",
                        {"name": "Hijack", "account_group_id": "{grp}"}),
}


def _tenant_rows(engine, org, company):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, org, company)
        return tuple(tuple(map(tuple, s.execute(text(sql)).all())) for sql in (
            "SELECT id, name, account_group_id FROM ledgers ORDER BY id",
            "SELECT id, name, gstin, state_code, address FROM parties "
            "ORDER BY id",
            "SELECT id FROM audit_logs ORDER BY id"))


@pytest.mark.parametrize("probe", _FOREIGN_PROBES)
def test_another_companys_ids_are_404(client, world, engine, probe):
    before = _tenant_rows(engine, world["org"], world["company"])
    client.post(f"/api/v1/orgs/{world['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})       # active → B
    own = client.get("/api/v1/ledgers").json()["ledgers"][0]["id"]
    method, path, body = _FOREIGN_PROBES[probe]
    fill = {"fy": world["fy"], "spare": world["spare"], "own": own,
            "party": world["party"]["party_id"],
            "grp": world["groups"]["Fixed Assets"]}
    if body is not None:
        body = {k: v.format(**fill) for k, v in body.items()}
    r = client.request(method, f"/api/v1/{path.format(**fill)}", json=body)
    assert r.status_code == 404, r.text
    assert "Kaveri" not in r.text and "Spare" not in r.text
    assert _tenant_rows(engine, world["org"], world["company"]) == before


def test_every_ledger_or_party_id_route_is_probed(client):
    """A new route addressing a ledger or party by id must be added to
    ``_FOREIGN_PROBES`` (or to the engine RLS test, for ``/entries``)."""
    found = {(method, route.path.removeprefix("/api/v1/"))
             for route in client.app.routes if isinstance(route, APIRoute)
             if "{ledger_id}" in route.path or "{party_id}" in route.path
             for method in route.methods}
    covered = {
        ("GET", "ledgers/{ledger_id}/statement"),
        ("PATCH", "masters/ledgers/{ledger_id}"),
        ("DELETE", "masters/ledgers/{ledger_id}"),
        ("PATCH", "parties/{party_id}"),
        ("DELETE", "parties/{party_id}"),
        # plan 0005 — probed in test_engine_rls_isolation
        ("GET", "ledgers/{ledger_id}/entries"),
    }
    assert found == covered
    probed = {(m, p.split("?")[0].replace("{spare}", "{ledger_id}")
               .replace("{own}", "{ledger_id}").replace("{party}", "{party_id}"))
              for m, p, _ in _FOREIGN_PROBES.values()}
    assert covered - {("GET", "ledgers/{ledger_id}/entries")} <= probed


def test_unknown_ids_are_404(client, world):
    for method, path in (("GET", "ledgers/{x}/statement"),
                         ("PATCH", "masters/ledgers/{x}"),
                         ("DELETE", "masters/ledgers/{x}"),
                         ("PATCH", "parties/{x}"), ("DELETE", "parties/{x}")):
        for x in (str(uuid.uuid4()), "not-a-uuid"):
            r = client.request(method, f"/api/v1/{path.format(x=x)}",
                               json={"name": "x"} if method == "PATCH" else None)
            assert r.status_code == 404, (method, path, x)
            assert isinstance(r.json()["detail"], str)
