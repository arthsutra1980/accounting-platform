"""Plan 0011 BE7 — M5 create / M6 edit / M9 delete parties, the bridge's
GSTIN-first party match, and M11 ``matched_party``."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.adapters.persistence import repositories as repo
from app.domain.validate import gstin_checksum
from app.services import extraction_bridge as eb
from app import deps
from test_bridge_route import (SELLER_GSTIN, _extractor, _items, _masters,
                               _reading, _tenant, env)  # noqa: F401
from test_fy_routes import _audit_rows, _read
from test_ledger_balances import _journal
from test_masters_ledgers import _create
from test_opening_balances import _books

GSTIN_K = "29BBBBB0000B1ZP"                  # valid, Karnataka
GSTIN_K2 = "29CCCCC0000C1Z" + gstin_checksum("29CCCCC0000C1Z")

ROW_KEYS = {"party_id", "ledger_id", "name", "gstin", "state_code",
            "state_name", "pan", "address", "pincode", "registration_type",
            "closing_net", "position", "can_delete",
            "reverse_charge_default"}


def _document(client, *invoices):
    """Upload distinct bytes each time (identical bytes dedupe to one
    document), with the reader returning ``invoices``."""
    client.app.dependency_overrides[deps.get_extractor] = (
        lambda: _extractor(list(invoices)))
    body = b"%PDF-1.4 fake " + uuid.uuid4().hex.encode()
    r = client.post("/api/v1/extract",
                    files={"files": ("inv.pdf", body, "application/pdf")})
    assert r.status_code == 202, r.text
    return r.json()["documents"][0]["id"]


def _new(client, **body):
    return client.post("/api/v1/parties", json=body)


def _edit(client, pid, body):
    return client.patch(f"/api/v1/parties/{pid}", json=body)


def _ledger_names(client):
    return {x["id"]: x["name"] for x in
            client.get("/api/v1/ledgers").json()["ledgers"]}


def _setup(client):
    org, co, fy, ids = _books(client)
    return {"org": org, "company": co, "fy": fy, "ids": ids}


# --- M5 ----------------------------------------------------------------------
def test_create_with_gstin_and_audit(client, engine):
    env_ = _setup(client)
    r = _new(client, party_type="supplier", name="  Kaveri Mills ",
             gstin=" 29bbbbb0000b1zp", pan="", address="  ", pincode="560001")
    assert r.status_code == 201, r.text
    row = r.json()["party"]
    assert set(row) == ROW_KEYS
    assert row == {**row, "name": "Kaveri Mills", "gstin": GSTIN_K,
                   "state_code": "29", "state_name": "Karnataka", "pan": None,
                   "address": None, "pincode": "560001",
                   "registration_type": "Regular", "closing_net": "0.00",
                   "position": "settled", "can_delete": True}
    assert _ledger_names(client)[row["ledger_id"]] == "Kaveri Mills"
    supp = client.get("/api/v1/parties").json()["parties"]["suppliers"]
    assert [x for x in supp if x["party_id"] == row["party_id"]] == [row]

    [audit] = _audit_rows(engine, env_, "party.create")
    assert audit.after_json["ledger_id"] == row["ledger_id"]
    assert audit.after_json["gstin"] == GSTIN_K
    assert all(a.entity_id != uuid.UUID(row["ledger_id"])
               for a in _audit_rows(engine, env_, "ledger.create"))


def test_create_without_gstin(client):
    _setup(client)
    r = _new(client, party_type="customer", name="Walk-in", state_code="07",
             registration_type="")
    assert r.status_code == 201, r.text
    row = r.json()["party"]
    assert (row["gstin"], row["state_code"], row["registration_type"]) == (
        None, "07", "Unregistered")


@pytest.mark.parametrize("body", [
    {"party_type": "both", "name": "X", "state_code": "27"},
    {"name": "X", "state_code": "27"},
    {"party_type": "customer", "name": "X"},                    # no state
    {"party_type": "customer", "name": "X", "state_code": "99"},
    {"party_type": "customer", "name": "X", "gstin": GSTIN_K,
     "state_code": "27"},                                       # disagrees
    {"party_type": "customer", "name": "X", "gstin": "29BBBBB0000B1ZQ"},
    {"party_type": "customer", "name": "X", "gstin": GSTIN_K,
     "registration_type": "Unregistered"},
    {"party_type": "customer", "name": "X", "state_code": "27",
     "registration_type": "Regular"},
    {"party_type": "customer", "name": "X", "state_code": "27",
     "registration_type": "Composition"},
    {"party_type": "customer", "name": "X", "state_code": "27", "pan": "ABC"},
    {"party_type": "customer", "name": "X", "state_code": "27",
     "pincode": "12345"},
    {"party_type": "customer", "name": "", "state_code": "27"},
    {"party_type": "customer", "name": "X", "state_code": 27},
    {"party_type": "customer", "name": "X", "state_code": "27", "kind": "x"},
])
def test_create_422(client, body):
    _setup(client)
    r = client.post("/api/v1/parties", json=body)
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str)


def test_create_409s(client):
    _setup(client)                     # has Acme (customer), HDFC, Cash
    assert _new(client, party_type="customer", name="Kaveri",
                gstin=GSTIN_K).status_code == 201
    r = _new(client, party_type="supplier", name="Other", gstin="29bbbbb0000b1zp")
    assert (r.status_code, r.json()["detail"]) == (
        409, f"GSTIN {GSTIN_K} is already used by 'Kaveri'")
    for name in ("acme", "HDFC", "cash"):
        r = _new(client, party_type="customer", name=name, state_code="27")
        assert r.status_code == 409, name
    r = _new(client, party_type="customer", name="Sales GST 18%",
             state_code="27")
    assert r.status_code == 409 and "reserved" in r.json()["detail"]
    # C3 refuses a taken GSTIN with the same message
    r = client.post("/api/v1/ledgers", json={"kind": "supplier", "name": "Z",
                                             "gstin": GSTIN_K})
    assert (r.status_code, r.json()["detail"]) == (
        409, f"GSTIN {GSTIN_K} is already used by 'Kaveri'")


# --- M6 ----------------------------------------------------------------------
def test_rename_renames_the_ledger_and_collisions_change_nothing(client, engine):
    env_ = _setup(client)
    row = _new(client, party_type="customer", name="Kaveri",
               gstin=GSTIN_K).json()["party"]
    r = _edit(client, row["party_id"], {"name": "Kaveri Mills Pvt Ltd"})
    assert r.status_code == 200, r.text
    assert r.json()["party"]["name"] == "Kaveri Mills Pvt Ltd"
    assert _ledger_names(client)[row["ledger_id"]] == "Kaveri Mills Pvt Ltd"
    [audit] = _audit_rows(engine, env_, "party.update")
    assert audit.before_json == {"name": "Kaveri"}
    assert audit.after_json == {"name": "Kaveri Mills Pvt Ltd"}

    for taken in ("hdfc", "ACME"):     # an unrelated ledger; another party
        r = _edit(client, row["party_id"], {"name": taken, "pan": "AAAAA0000A"})
        assert r.status_code == 409
    after = client.get("/api/v1/parties").json()["parties"]["customers"]
    mine = next(x for x in after if x["party_id"] == row["party_id"])
    assert (mine["name"], mine["pan"]) == ("Kaveri Mills Pvt Ltd", None)
    # case-only rename of itself is fine
    r = _edit(client, row["party_id"], {"name": "KAVERI MILLS PVT LTD"})
    assert r.status_code == 200
    assert _ledger_names(client)[row["ledger_id"]] == "KAVERI MILLS PVT LTD"


def test_gstin_rules_on_edit(client, engine):
    env_ = _setup(client)
    a = _new(client, party_type="customer", name="A", gstin=GSTIN_K).json()["party"]
    b = _new(client, party_type="supplier", name="B", gstin=GSTIN_K2).json()["party"]
    # unchanged GSTIN (other spelling) is not a change → no audit, no 409
    r = _edit(client, a["party_id"], {"gstin": "29bbbbb0000b1zp", "state_code": "29"})
    assert r.status_code == 200 and _audit_rows(engine, env_, "party.update") == []
    # taking another party's GSTIN → 409
    r = _edit(client, a["party_id"], {"gstin": GSTIN_K2})
    assert r.status_code == 409 and "'B'" in r.json()["detail"]
    # state that disagrees with the GSTIN → 422
    assert _edit(client, b["party_id"], {"state_code": "27"}).status_code == 422
    # clearing the GSTIN: state must be valid; registration → Unregistered
    r = _edit(client, b["party_id"], {"gstin": ""})
    assert r.status_code == 200, r.text
    assert (r.json()["party"]["gstin"], r.json()["party"]["state_code"],
            r.json()["party"]["registration_type"]) == (None, "29",
                                                       "Unregistered")
    r = _edit(client, b["party_id"], {"gstin": GSTIN_K2,
                                      "registration_type": "Composition"})
    assert r.json()["party"]["registration_type"] == "Composition"
    assert _edit(client, b["party_id"], {"party_type": "customer"}
                 ).status_code == 422
    assert _edit(client, b["party_id"], {"pincode": 560001}).status_code == 422
    assert _edit(client, str(uuid.uuid4()), {"name": "x"}).status_code == 404


def test_legacy_party_with_blank_state_can_be_renamed(client, engine):
    env_ = _setup(client)
    org, co = env_["org"], env_["company"]

    def legacy(s):
        cid = uuid.UUID(co)
        p = repo.SqlPartyRepo(s).create(org_id=uuid.UUID(org), company_id=cid,
                                        name="Old Trader", party_type="both")
        deb = repo.SqlLedgerRepo(s).find_by_code(cid, "SUNDRY_DEBTORS")
        repo.SqlLedgerRepo(s).create(
            org_id=uuid.UUID(org), company_id=cid,
            account_group_id=deb.account_group_id, name="Old Trader",
            party_id=p.id)
        return str(p.id)
    pid = _read(engine, env_, legacy)
    r = _edit(client, pid, {"name": "Old Traders", "address": "MG Road"})
    assert r.status_code == 200, r.text
    assert (r.json()["party"]["state_code"], r.json()["party"]["address"]) == (
        "", "MG Road")
    # touching the registration triple needs a valid state
    assert _edit(client, pid, {"registration_type": "Unregistered"}
                 ).status_code == 422


def test_state_edit_leaves_posted_vouchers_alone(client, engine):
    env_ = _setup(client)
    ids = env_["ids"]                            # Acme: customer, state 27
    pid = client.get("/api/v1/parties").json()["parties"]["customers"][0][
        "party_id"]
    vid = _journal(client, env_["fy"], "2026-05-01", ids["acme"], ids["hdfc"],
                   "500.00")
    before = client.get(f"/api/v1/vouchers/{vid}").json()

    def entries(s):
        return s.execute(text("SELECT ledger_id, debit, credit FROM "
                              "ledger_entries ORDER BY id")).all()
    e_before = _read(engine, env_, entries)
    r = _edit(client, pid, {"state_code": "29"})
    assert r.status_code == 200 and r.json()["party"]["state_code"] == "29"
    assert r.json()["party"]["closing_net"] == "500.00"
    assert client.get(f"/api/v1/vouchers/{vid}").json() == before
    assert _read(engine, env_, entries) == e_before


# --- M9 ----------------------------------------------------------------------
def test_delete_party(client, engine):
    env_ = _setup(client)
    row = _new(client, party_type="supplier", name="Gone Soon",
               state_code="27").json()["party"]
    r = client.delete(f"/api/v1/parties/{row['party_id']}")
    assert r.status_code == 204
    assert row["ledger_id"] not in _ledger_names(client)
    [audit] = _audit_rows(engine, env_, "party.delete")
    assert audit.before_json["ledger_id"] == row["ledger_id"]
    assert client.delete(f"/api/v1/parties/{row['party_id']}").status_code == 404

    acme = client.get("/api/v1/parties").json()["parties"]["customers"][0]
    _journal(client, env_["fy"], "2026-05-01", acme["ledger_id"],
             env_["ids"]["hdfc"], "1.00", post=False)          # draft only
    r = client.delete(f"/api/v1/parties/{acme['party_id']}")
    assert (r.status_code, r.json()["detail"]) == (
        409, "This party is in use, so it can't be deleted")


# --- bridge: GSTIN first, then name (BE7) + M11 ------------------------------
def _party_id(engine, env, name):
    with _tenant(engine, env) as s:
        return repo.SqlPartyRepo(s).find_by_name(uuid.UUID(env["a"]), name).id


def test_renamed_party_is_found_by_gstin_and_flagged(client, engine, env):
    first = _document(client, _reading("Seller One"))
    assert _items(client, first)[0]["status"] == "created"
    pid = str(_party_id(engine, env, "Seller One"))
    assert _edit(client, pid, {"name": "Seller One Pvt Ltd"}).status_code == 200

    doc = _document(client, _reading("Seller One", number="INV-9"))
    assert _items(client, doc)[0]["status"] == "created"
    parties, _ledgers = _masters(engine, env)
    assert "Seller One" not in parties and "Seller One Pvt Ltd" in parties
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert inv["matched_party"] == {
        "party_id": pid, "name": "Seller One Pvt Ltd", "gstin": SELLER_GSTIN,
        "name_differs": True, "gstin_differs": False}
    # both drafts post to the one party ledger
    vouchers = client.get("/api/v1/vouchers").json()["vouchers"]
    party_ledger = {ln["ledger_id"] for v in vouchers for ln in v["lines"]}
    assert len([x for x in party_ledger
                if _ledger_names(client).get(x) == "Seller One Pvt Ltd"]) == 1


def test_a_customers_gstin_is_reused_for_a_purchase(client, engine, env):
    row = _new(client, party_type="customer", name="Both Ways Co",
               gstin=SELLER_GSTIN).json()["party"]
    doc = _document(client, _reading("Both Ways Company"))
    assert _items(client, doc)[0]["status"] == "created"
    parties, _ = _masters(engine, env)
    assert "Both Ways Company" not in parties
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert inv["matched_party"]["party_id"] == row["party_id"]
    assert inv["matched_party"]["name_differs"] is True
    assert inv["party_is_new"] is False


def test_no_gstin_falls_back_to_name(client, engine, env):
    _new(client, party_type="supplier", name="Local Shop", state_code="27")
    doc = _document(client, _reading("local shop", party_gstin=""))
    assert _items(client, doc)[0]["status"] == "created"
    parties, _ = _masters(engine, env)
    assert "local shop" not in parties                  # matched by name
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert inv["matched_party"]["name"] == "Local Shop"
    assert inv["matched_party"]["name_differs"] is False
    assert inv["matched_party"]["gstin_differs"] is False
    # documented limitation: a renamed party without a GSTIN is not matched
    pid = inv["matched_party"]["party_id"]
    assert _edit(client, pid, {"name": "Local Shop & Co"}).status_code == 200
    doc2 = _document(client, _reading("Local Shop", party_gstin="",
                                      number="INV-2"))
    assert _items(client, doc2)[0]["status"] == "created"
    assert "Local Shop" in _masters(engine, env)[0]


def test_unbridged_document_has_no_matched_party(client, env):
    doc = _document(client, _reading("Seller One"))
    [inv] = client.get(f"/api/v1/documents/{doc}").json()["invoices"]
    assert inv["matched_party"] is None


def test_resolver_normalises_the_gstin(db, set_tenant, seed_org_company):
    from _c3_helpers import seed_masters
    org_id, co = seed_org_company
    set_tenant(org_id, co)
    seed_masters(db, org_id, co)
    parties = repo.SqlPartyRepo(db)
    known = parties.create(org_id=org_id, company_id=co, name="Known",
                           party_type="supplier", gstin=SELLER_GSTIN,
                           state_code="07")

    def resolve(name, gstin):
        inv = SimpleNamespace(
            party_name=name, party_gstin=gstin, party_state_code="07",
            party_address="", party_pincode="", party_registration_type="",
            accounting_classification="x")
        return eb._Resolver(
            invoice=inv, org_id=org_id, company_id=co, direction="purchase",
            ledger_repo=repo.SqlLedgerRepo(db),
            account_group_repo=repo.SqlAccountGroupRepo(db),
            party_repo=parties)._find_or_create_party()
    assert resolve("Other Name", SELLER_GSTIN.lower()).id == known.id
    assert resolve("Other Name", " " + SELLER_GSTIN[:7] + " " + SELLER_GSTIN[7:]
                   ).id == known.id
    made = resolve("Fresh", GSTIN_K.lower())
    assert made.id != known.id and made.gstin == GSTIN_K
