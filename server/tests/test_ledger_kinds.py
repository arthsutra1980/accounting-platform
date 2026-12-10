"""Plan 0009 BE3 — ledger ``kind`` rules (contract C1) + GET /ledgers additive
fields + GET /account-groups (contract C2)."""
from __future__ import annotations

import uuid

import pytest

from app.domain import coa
from app.domain.ledger_kind import ledger_kind
from app.ports import dto

from test_accounting_api import _create_fy, _new_client, _org_company, _signin

C1_KEYS = {"id", "account_group_id", "party_id", "name", "code", "is_system",
           "group_name", "nature", "kind",
           "reverse_charge_default"}                 # plan 0018 E-C4
C2_KEYS = {"id", "parent_id", "name", "nature", "is_system",
           # plan 0015 G1 (additive)
           "ledger_count", "child_count", "used", "locked_children"}

_ORG, _CO = uuid.uuid4(), uuid.uuid4()


def _group(name, nature):
    return dto.AccountGroup(id=uuid.uuid4(), org_id=_ORG, company_id=_CO,
                            parent_id=None, name=name, nature=nature,
                            is_system=True)


def _ledger(group, code=None, party=None):
    return dto.Ledger(id=uuid.uuid4(), org_id=_ORG, company_id=_CO,
                      account_group_id=group.id,
                      party_id=party.id if party else None, name="L",
                      code=code, is_system=code is not None)


def _party(party_type):
    return dto.Party(id=uuid.uuid4(), org_id=_ORG, company_id=_CO, name="P",
                     party_type=party_type, gstin=None, state_code="27",
                     pan=None, address=None, pincode=None,
                     registration_type="Unregistered")


CA = _group(coa.GRP_CURRENT_ASSETS, "asset")
CL = _group(coa.GRP_CURRENT_LIABILITIES, "liability")
DT = _group(coa.GRP_DUTIES_AND_TAXES, "liability")
IE = _group(coa.GRP_INDIRECT_EXPENSES, "expense")
SA = _group(coa.GRP_SALES, "income")
CAP = _group(coa.GRP_CAPITAL, "equity")


@pytest.mark.parametrize("ledger,group,party,expected", [
    (_ledger(_group(coa.GRP_CASH_IN_HAND, "asset"), "CASH"),
     _group(coa.GRP_CASH_IN_HAND, "asset"), None, "cash"),
    (None, _group(coa.GRP_BANK_ACCOUNTS, "asset"), None, "bank"),
    (_ledger(CA, coa.CODE_SUNDRY_DEBTORS), CA, None, "customer"),
    (None, CA, _party("customer"), "customer"),
    (_ledger(CL, coa.CODE_SUNDRY_CREDITORS), CL, None, "supplier"),
    (None, CL, _party("supplier"), "supplier"),
    (_ledger(DT, coa.CODE_INPUT_CGST), DT, None, "tax"),
    (_ledger(DT, coa.CODE_OUTPUT_IGST), DT, None, "tax"),
    (_ledger(IE, coa.CODE_ROUND_OFF), IE, None, "other"),
    (None, IE, None, "expense"),
    (None, SA, None, "sales"),          # plan 0010 K11 (was income in v1)
    (None, _group(coa.GRP_INDIRECT_INCOMES, "income"), None, "income"),
    (_ledger(CAP, coa.CODE_RETAINED_EARNINGS), CAP, None, "other"),
    (None, CA, _party("both"), "other"),
])
def test_kind_rules(ledger, group, party, expected):
    ledger = ledger or _ledger(group, party=party)
    assert ledger_kind(ledger, group, party) == expected


def test_kind_rule_order_cash_group_beats_party():
    grp = _group(coa.GRP_CASH_IN_HAND, "asset")
    p = _party("customer")
    assert ledger_kind(_ledger(grp, party=p), grp, p) == "cash"


def test_get_ledgers_and_account_groups_shapes(client):
    _org_company(client)
    _create_fy(client)                       # seeds the masters
    ledgers = client.get("/api/v1/ledgers").json()["ledgers"]
    assert ledgers and all(set(x) == C1_KEYS for x in ledgers)
    by_code = {x["code"]: x for x in ledgers if x["code"]}
    assert by_code["CASH"]["kind"] == "cash"
    assert by_code["CASH"]["group_name"] == "Cash-in-Hand"
    assert by_code["CASH"]["nature"] == "asset"
    assert by_code["SUNDRY_DEBTORS"]["kind"] == "customer"
    assert by_code["SUNDRY_CREDITORS"]["kind"] == "supplier"
    assert by_code["OUTPUT_IGST"]["kind"] == "tax"
    assert by_code["ROUND_OFF"]["kind"] == "other"
    assert by_code["RETAINED_EARNINGS"]["kind"] == "other"

    r = client.get("/api/v1/account-groups")
    assert r.status_code == 200
    groups = r.json()["account_groups"]
    assert all(set(g) == C2_KEYS for g in groups)
    names = {g["name"]: g for g in groups}
    assert names["Bank Accounts"]["parent_id"] == names["Current Assets"]["id"]
    assert names["Indirect Expenses"]["nature"] == "expense"
    assert names["Capital Account"]["parent_id"] is None


def test_account_groups_needs_vouchers_read(client):
    org_id, company_id = _org_company(client)
    _create_fy(client)
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "aud@x.com",
                      "grants": [{"company_id": company_id, "role": "auditor"}]})
    aud = _new_client(client)
    _signin(aud, "aud", "aud@x.com")
    assert aud.get("/api/v1/account-groups").status_code == 200   # vouchers:read


# --- plan 0010 BE3 (K11): purchase / sales kinds ------------------------------
PU = _group(coa.GRP_PURCHASE, "expense")
_SUB_PU = dto.AccountGroup(id=uuid.uuid4(), org_id=_ORG, company_id=_CO,
                           parent_id=PU.id, name="Import Purchases",
                           nature="expense", is_system=False)


@pytest.mark.parametrize("ledger,group,lineage,expected", [
    (None, PU, None, "purchase"),
    (None, SA, None, "sales"),
    (None, _SUB_PU, ("Import Purchases", coa.GRP_PURCHASE), "purchase"),
    (None, IE, None, "expense"),
    (_ledger(IE, coa.CODE_ROUND_OFF), IE, None, "other"),
    (_ledger(CAP, coa.CODE_OPENING_DIFF), CAP, None, "other"),
])
def test_k11_kind_rules(ledger, group, lineage, expected):
    ledger = ledger or _ledger(group)
    assert ledger_kind(ledger, group, None, lineage) == expected


def test_k11_kinds_over_the_api(client):
    """"Purchase GST 18%" → purchase, "Sales GST 18%" → sales, Office Rent
    stays expense; an expense ledger under Purchase Accounts → 422."""
    _org_company(client)
    fy = _create_fy(client)
    led = lambda body: client.post("/api/v1/ledgers", json=body)  # noqa: E731
    rent = led({"kind": "expense", "name": "Office Rent"}).json()["ledger"]
    assert rent["kind"] == "expense"
    cust = led({"kind": "customer", "name": "Acme", "state_code": "27"}
               ).json()["ledger"]["id"]
    supp = led({"kind": "supplier", "name": "Steel", "state_code": "27"}
               ).json()["ledger"]["id"]
    for etype, party in (("sales", cust), ("purchase", supp)):
        r = client.post("/api/v1/entries", json={
            "type": etype, "fy_id": fy, "date": "2026-04-30",
            "party_ledger_id": party, "taxable_value": "100.00",
            "gst_rate": "18", "place_of_supply": "intra"})
        assert r.status_code == 201, r.text
    kinds = {x["name"]: x["kind"]
             for x in client.get("/api/v1/ledgers").json()["ledgers"]}
    assert kinds["Purchase GST 18%"] == "purchase"
    assert kinds["Sales GST 18%"] == "sales"
    assert kinds["Office Rent"] == "expense"
    assert kinds["Opening Balance Difference"] == "other"

    groups = {g["name"]: g for g in
              client.get("/api/v1/account-groups").json()["account_groups"]}
    r = led({"kind": "expense", "name": "Freight",
             "account_group_id": groups["Purchase Accounts"]["id"]})
    assert r.status_code == 422, r.text
    assert "Purchase Accounts" in r.json()["detail"]
