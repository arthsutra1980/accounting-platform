"""C0.2–C0.6: masters-lite seeding, per-rate nominals, party↔ledger, RLS.

Each test proves one C0 ``_accept:`` criterion against Postgres, under the
request RLS context (``set_tenant``). The ``db`` fixture rolls everything back.
"""
from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.adapters.persistence import repositories as repo
from app.domain import coa
from app.ports.ledger_repo import DuplicateLedgerName
from app.ports.party_repo import DuplicatePartyName
from app.services import masters_seed


def _two_companies(db):
    """One org, two companies (identity plane — no RLS). Returns (org, a, b)."""
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="Seed Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def _repos(db):
    return (repo.SqlAccountGroupRepo(db), repo.SqlLedgerRepo(db),
            repo.SqlVoucherTypeRepo(db), repo.SqlPartyRepo(db))


def _seed(db, org_id, company_id):
    groups, ledgers, vtypes, _ = _repos(db)
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id, groups=groups, ledgers=ledgers,
        voucher_types=vtypes)


# --- C0.4/C0.5: seeding yields the full set, idempotently --------------------
def test_seed_is_idempotent_and_complete(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    groups, ledgers, vtypes, _ = _repos(db)
    set_tenant(org_id, a)

    _seed(db, org_id, a)
    g1 = len(groups.list_for_company(a))
    l1 = len(ledgers.list_for_company(a))
    v1 = len(vtypes.list_for_company(a))
    assert g1 == len(coa.DEFAULT_GROUPS)
    assert l1 == len(coa.SYSTEM_LEDGERS)         # incl. Cash (plan 0009)
    assert v1 == len(coa.DEFAULT_VOUCHER_TYPES)  # 7 voucher types

    # re-run → no duplicates (idempotent)
    _seed(db, org_id, a)
    assert len(groups.list_for_company(a)) == g1
    assert len(ledgers.list_for_company(a)) == l1
    assert len(vtypes.list_for_company(a)) == v1


def test_seed_creates_cash_and_bank_groups_and_cash_ledger(db, set_tenant):
    """Plan 0009 BE1: Cash-in-Hand + Bank Accounts (asset, under Current
    Assets) and a system Cash ledger; a re-run adds no duplicates."""
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    _seed(db, org_id, a)
    current = groups.find_by_name(a, coa.GRP_CURRENT_ASSETS)
    rows = groups.list_for_company(a)
    for name in (coa.GRP_CASH_IN_HAND, coa.GRP_BANK_ACCOUNTS):
        matches = [g for g in rows if g.name == name]
        assert len(matches) == 1
        assert matches[0].nature == coa.NATURE_ASSET
        assert matches[0].parent_id == current.id
        assert matches[0].is_system
    cash = ledgers.find_by_code(a, coa.CODE_CASH)
    assert cash is not None and cash.name == "Cash" and cash.is_system
    cash_grp = groups.find_by_name(a, coa.GRP_CASH_IN_HAND)
    assert cash.account_group_id == cash_grp.id
    assert [x.code for x in ledgers.list_for_company(a)].count("CASH") == 1


def test_seed_creates_sundry_sub_groups_holding_control_ledgers(db, set_tenant):
    """Plan 0016 BE1 (ADR-0036): built-in Sundry Debtors / Sundry Creditors
    sub-groups, each holding its control ledger; a re-run adds no duplicates."""
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    _seed(db, org_id, a)
    rows = groups.list_for_company(a)
    for name, parent, nature, code in (
            (coa.GRP_SUNDRY_DEBTORS, coa.GRP_CURRENT_ASSETS,
             coa.NATURE_ASSET, coa.CODE_SUNDRY_DEBTORS),
            (coa.GRP_SUNDRY_CREDITORS, coa.GRP_CURRENT_LIABILITIES,
             coa.NATURE_LIABILITY, coa.CODE_SUNDRY_CREDITORS)):
        matches = [g for g in rows if g.name == name]
        assert len(matches) == 1
        sub = matches[0]
        assert sub.is_system and sub.nature == nature
        assert sub.parent_id == groups.find_by_name(a, parent).id
        control = ledgers.find_by_code(a, code)
        assert control.account_group_id == sub.id
        assert control.name == name and control.is_system


def test_system_ledgers_resolve_by_stable_code(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)

    # every stable code resolves, and lands under the right-nature group
    group_nature = {g.id: g.nature for g in groups.list_for_company(a)}
    for spec in coa.SYSTEM_LEDGERS:
        led = ledgers.find_by_code(a, spec.code)
        assert led is not None, f"missing system ledger {spec.code}"
        assert led.is_system is True
        assert led.name == spec.name
    # tax heads sit under a liability group (Duties & Taxes)
    cgst = ledgers.find_by_code(a, coa.CODE_INPUT_CGST)
    assert group_nature[cgst.account_group_id] == coa.NATURE_LIABILITY
    # round off sits under an expense group
    roff = ledgers.find_by_code(a, coa.CODE_ROUND_OFF)
    assert group_nature[roff.account_group_id] == coa.NATURE_EXPENSE


def test_voucher_types_have_distinct_number_series(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    _g, _l, vtypes, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)

    rows = vtypes.list_for_company(a)
    assert len(rows) == 9
    codes = {v.code for v in rows}
    assert codes == {s.code for s in coa.DEFAULT_VOUCHER_TYPES}
    # plan 0018 B1: the GST note types, own series (CN / DN)
    notes = {v.code: (v.nature, v.number_prefix) for v in rows
             if v.code in ("CREDIT_NOTE", "DEBIT_NOTE")}
    assert notes == {"CREDIT_NOTE": ("credit_note", "CN"),
                     "DEBIT_NOTE": ("debit_note", "DN")}
    # distinct prefixes ⇒ distinct printed number series
    prefixes = [v.number_prefix for v in rows]
    assert len(set(prefixes)) == len(prefixes)
    assert all(v.number_width > 0 for v in rows)


# --- C0.6: per-rate nominal resolution is stable -----------------------------
def test_per_rate_nominal_is_stable(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)

    first = masters_seed.resolve_purchase_nominal(
        org_id=org_id, company_id=a, rate=18, groups=groups, ledgers=ledgers)
    again = masters_seed.resolve_purchase_nominal(
        org_id=org_id, company_id=a, rate=18, groups=groups, ledgers=ledgers)
    assert first.id == again.id                 # same ledger, not a duplicate
    assert first.name == "Purchase GST 18%"

    # exempted (rate 0) + sales side land under the correct groups
    exempt = masters_seed.resolve_purchase_nominal(
        org_id=org_id, company_id=a, rate=0, groups=groups, ledgers=ledgers)
    assert exempt.name == "Purchase exempted"
    sales = masters_seed.resolve_sales_nominal(
        org_id=org_id, company_id=a, rate=18, groups=groups, ledgers=ledgers)
    assert sales.name == "Sales GST 18%"
    assert sales.account_group_id != first.account_group_id  # Sales vs Purchase


# --- C0.2: a party links to exactly one control ledger; dup names rejected ---
def test_party_links_to_one_control_ledger(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, parties = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)

    debtors_group = groups.find_by_name(a, coa.GRP_CURRENT_ASSETS)
    party = parties.create(org_id=org_id, company_id=a, name="ABC Traders",
                           party_type="customer", state_code="27")
    # the party's AR sub-ledger carries party_id (identity on party, balance here)
    sub = ledgers.create(org_id=org_id, company_id=a,
                         account_group_id=debtors_group.id, name="ABC Traders",
                         party_id=party.id)
    assert sub.party_id == party.id

    # a second ledger for the SAME party is rejected (one control ledger); the
    # repo's SAVEPOINT maps the unique violation to a typed error.
    with pytest.raises((IntegrityError, DuplicateLedgerName)):
        ledgers.create(org_id=org_id, company_id=a,
                       account_group_id=debtors_group.id,
                       name="ABC Traders (dup)", party_id=party.id)

    # duplicate party name is rejected
    with pytest.raises(DuplicatePartyName):
        parties.create(org_id=org_id, company_id=a, name="ABC Traders")


def test_duplicate_ledger_name_rejected(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    grp = groups.find_by_name(a, coa.GRP_INDIRECT_EXPENSES)
    ledgers.create(org_id=org_id, company_id=a, account_group_id=grp.id,
                   name="Bank Charges")
    with pytest.raises(DuplicateLedgerName):
        ledgers.create(org_id=org_id, company_id=a, account_group_id=grp.id,
                       name="Bank Charges")


# --- C0.1: RLS blocks cross-company reads ------------------------------------
def test_rls_blocks_cross_company_masters(db, set_tenant):
    org_id, a, b = _two_companies(db)
    groups, ledgers, vtypes, parties = _repos(db)

    set_tenant(org_id, a)
    _seed(db, org_id, a)
    parties.create(org_id=org_id, company_id=a, name="Only-A Party")

    # switch to company B: none of A's masters are visible
    set_tenant(org_id, b)
    assert groups.list_for_company(a) == []
    assert ledgers.list_for_company(a) == []
    assert vtypes.list_for_company(a) == []
    assert parties.list_for_company(a) == []
    # and a code lookup that exists for A finds nothing under B's context
    assert ledgers.find_by_code(a, coa.CODE_OUTPUT_IGST) is None


def test_seed_creates_opening_difference_ledger_once(db, set_tenant):
    """Plan 0010 BE1 (K12): a system "Opening Balance Difference" ledger under
    Capital Account, exactly once per company even after a re-seed."""
    org_id, a, b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    for cid in (a, b):
        set_tenant(org_id, cid)
        _seed(db, org_id, cid)
        _seed(db, org_id, cid)
        diff = ledgers.find_by_code(cid, coa.CODE_OPENING_DIFF)
        assert diff is not None and diff.is_system
        assert diff.name == "Opening Balance Difference"
        cap = groups.find_by_name(cid, coa.GRP_CAPITAL)
        assert diff.account_group_id == cap.id and cap.nature == "equity"
        assert [x.code for x in ledgers.list_for_company(cid)].count(
            coa.CODE_OPENING_DIFF) == 1


def test_seed_creates_capital_ledger_once(db, set_tenant):
    """Plan 0010 BE10: a system "Capital" ledger under Capital Account, once
    per company even after a re-seed."""
    org_id, a, b = _two_companies(db)
    groups, ledgers, _vt, _ = _repos(db)
    for cid in (a, b):
        set_tenant(org_id, cid)
        _seed(db, org_id, cid)
        _seed(db, org_id, cid)
        cap = ledgers.find_by_code(cid, coa.CODE_CAPITAL)
        assert cap is not None and cap.is_system and cap.name == "Capital"
        assert cap.account_group_id == groups.find_by_name(cid, coa.GRP_CAPITAL).id
        assert [x.code for x in ledgers.list_for_company(cid)].count(
            coa.CODE_CAPITAL) == 1
