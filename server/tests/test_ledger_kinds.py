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
           "group_name", "nature", "kind"}
C2_KEYS = {"id", "parent_id", "name", "nature", "is_system"}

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
    (None, SA, None, "income"),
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
