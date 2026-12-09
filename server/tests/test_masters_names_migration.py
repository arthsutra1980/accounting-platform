"""Plan 0011 BE2 — case-insensitive unique names + one party per GSTIN.

* the migration's pre-flight aborts (changing nothing) while case-only name
  duplicates or normalised-GSTIN duplicates exist, listing company + values;
  once fixed it upgrades, normalises stored GSTINs, and down/up is clean;
* the repos: case-insensitive ``find_by_name``, ``find_by_gstin``,
  ``find_by_party``; the DB indexes map to ``DuplicateLedgerName`` /
  ``DuplicatePartyName`` / ``DuplicatePartyGstin`` (→ 409, never 500);
* a concurrent create of "Acme" / "acme" yields one 201 and one 409.
"""
from __future__ import annotations

import os
import threading
import time

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import (make_engine, make_session_factory,
                                         normalize_database_url, set_rls_context)
from app.ports.ledger_repo import DuplicateLedgerName
from app.ports.party_repo import DuplicatePartyGstin, DuplicatePartyName
from app.services import ledgers as ledger_service
from app.services import masters_seed
from test_cash_bank_backfill_migration import _cfg

from _c3_helpers import seed_masters, two_companies

from _schema_shims import add_company_c1, drop_company_c1

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
_REV_BEFORE = "a2d7e4b9c013"
_REV = "c7e3f1a9b2d4"


@pytest.fixture()
def throwaway_db_url():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    base = make_url(normalize_database_url(TEST_DATABASE_URL))
    db_name = "ledgerflow_masters_names_test"
    admin = create_engine(base.set(database="postgres"),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    yield base.set(database=db_name).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"), {"d": db_name})
        conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    admin.dispose()


def _version(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT version_num FROM alembic_version")).scalar()


# --- migration ---------------------------------------------------------------
def test_preflight_aborts_on_duplicates_then_upgrades(throwaway_db_url):
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, _REV_BEFORE)
    add_company_c1(engine)                # the ORM is at head (plan 0018 C1)

    with Session(engine) as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Old Firm")
        co = repo.SqlCompanyRepo(s).create(org.id, {"name": "Old Co", "gstin": ""})
        set_rls_context(s, org.id, co.id)
        grp = repo.SqlAccountGroupRepo(s).create(
            org_id=org.id, company_id=co.id, name="Current Assets",
            nature="asset", is_system=True)
        led, par = repo.SqlLedgerRepo(s), repo.SqlPartyRepo(s)
        led.create(org_id=org.id, company_id=co.id, account_group_id=grp.id,
                   name="Acme")
        dup_led = led.create(org_id=org.id, company_id=co.id,
                             account_group_id=grp.id, name="ACME")
        par.create(org_id=org.id, company_id=co.id, name="Beta",
                   gstin="27AAAAA0000A1Z5")
        dup_par = par.create(org_id=org.id, company_id=co.id, name="Beta Two",
                             gstin="27aaaaa0000a1z5")
        keep = par.create(org_id=org.id, company_id=co.id, name="Gamma",
                          gstin="29bbbbb0000b1z5")
        org_id, co_id = org.id, co.id

    with pytest.raises(RuntimeError) as err:
        command.upgrade(cfg, _REV)
    msg = str(err.value)
    assert str(co_id) in msg
    assert "Acme | ACME" in msg or "ACME | Acme" in msg
    assert "27AAAAA0000A1Z5" in msg and "Beta | Beta Two" in msg
    assert _version(engine) == _REV_BEFORE           # rolled back whole

    with Session(engine) as s, s.begin():
        set_rls_context(s, org_id, co_id)
        s.execute(text("DELETE FROM ledgers WHERE id = :i"), {"i": dup_led.id})
        s.execute(text("DELETE FROM parties WHERE id = :i"), {"i": dup_par.id})

    command.upgrade(cfg, _REV)
    assert _version(engine) == _REV
    with Session(engine) as s, s.begin():
        set_rls_context(s, org_id, co_id)
        assert repo.SqlPartyRepo(s).get(keep.id).gstin == "29BBBBB0000B1Z5"
        rows = s.execute(text(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname IN "
            "('ledgers', 'parties')")).scalars().all()
        assert rows == [True, True]

    command.downgrade(cfg, _REV_BEFORE)
    command.upgrade(cfg, _REV)
    drop_company_c1(engine)
    command.upgrade(cfg, "head")      # models track head (later plans add tables)
    command.check(cfg)
    engine.dispose()


# --- repos (inside the rolled-back test transaction) --------------------------
@pytest.fixture()
def tenant(db):
    org_id, a, _b = two_companies(db)
    set_rls_context(db, org_id, a)
    seed_masters(db, org_id, a)
    grp = repo.SqlAccountGroupRepo(db).find_by_name(a, "Current Assets")
    return org_id, a, grp.id


def test_ledger_names_are_case_insensitive(db, tenant):
    org_id, co, gid = tenant
    led = repo.SqlLedgerRepo(db)
    made = led.create(org_id=org_id, company_id=co, account_group_id=gid,
                      name="Acme Traders")
    assert led.find_by_name(co, "ACME traders").id == made.id
    with pytest.raises(DuplicateLedgerName):
        led.create(org_id=org_id, company_id=co, account_group_id=gid,
                   name="acme TRADERS")
    # the session is still usable (savepoint) and the original stands
    assert led.find_by_name(co, "Acme Traders").name == "Acme Traders"


def test_party_name_and_gstin_clashes_are_typed(db, tenant):
    org_id, co, gid = tenant
    par, led = repo.SqlPartyRepo(db), repo.SqlLedgerRepo(db)
    p = par.create(org_id=org_id, company_id=co, name="Acme",
                   gstin="27AAAAA0000A1Z5", state_code="27")
    assert par.find_by_name(co, "aCmE").id == p.id
    assert par.find_by_gstin(co, "27AAAAA0000A1Z5").id == p.id
    assert par.find_by_gstin(co, "") is None
    with pytest.raises(DuplicatePartyName):
        par.create(org_id=org_id, company_id=co, name="ACME")
    with pytest.raises(DuplicatePartyGstin):
        par.create(org_id=org_id, company_id=co, name="Other",
                   gstin="27AAAAA0000A1Z5")
    # blank / missing GSTINs never clash
    par.create(org_id=org_id, company_id=co, name="No GST 1", gstin="")
    par.create(org_id=org_id, company_id=co, name="No GST 2", gstin="")
    par.create(org_id=org_id, company_id=co, name="No GST 3")
    par.create(org_id=org_id, company_id=co, name="No GST 4")
    x = led.create(org_id=org_id, company_id=co, account_group_id=gid,
                   name="Acme", party_id=p.id)
    assert led.find_by_party(p.id).id == x.id


def test_c3_case_duplicate_and_gstin_duplicate_are_409(client):
    from test_accounting_api import _create_fy, _org_company
    _org_company(client)
    _create_fy(client)
    body = {"kind": "customer", "name": "Acme", "gstin": "29BBBBB0000B1ZP"}
    assert client.post("/api/v1/ledgers", json=body).status_code == 201
    r = client.post("/api/v1/ledgers", json={**body, "name": "ACME"})
    assert r.status_code == 409 and isinstance(r.json()["detail"], str)
    r = client.post("/api/v1/ledgers", json={**body, "name": "Other",
                                              "gstin": "29bbbbb0000b1zp"})
    assert r.status_code == 409 and isinstance(r.json()["detail"], str)


# --- concurrency (real committing transactions) --------------------------------
@pytest.fixture()
def fresh_db_url(throwaway_db_url):
    from alembic import command
    command.upgrade(_cfg(throwaway_db_url), "head")
    return throwaway_db_url


def test_concurrent_case_variant_creates_one_wins(fresh_db_url):
    engine = make_engine(fresh_db_url)
    factory = make_session_factory(engine)
    with factory() as s, s.begin():
        org = repo.SqlOrgRepo(s).create(name="Race Firm")
        co = repo.SqlCompanyRepo(s).create(org.id, {"name": "Co", "gstin": ""})
        set_rls_context(s, org.id, co.id)
        masters_seed.seed_company_masters(
            org_id=org.id, company_id=co.id,
            groups=repo.SqlAccountGroupRepo(s), ledgers=repo.SqlLedgerRepo(s),
            voucher_types=repo.SqlVoucherTypeRepo(s))
        org_id, co_id = org.id, co.id

    def create(s, name):
        set_rls_context(s, org_id, co_id)
        return ledger_service.create_ledger(
            ledger_service.NewLedger(kind="bank", name=name), org_id=org_id,
            company_id=co_id, actor_user_id=None,
            groups=repo.SqlAccountGroupRepo(s), ledgers=repo.SqlLedgerRepo(s),
            parties=repo.SqlPartyRepo(s), audit_repo=repo.SqlAuditLogRepo(s))

    outcome = {}
    first = factory()
    first.begin()
    create(first, "Acme")                 # inserted, NOT yet committed

    def second():
        with factory() as s:
            s.begin()
            try:
                create(s, "acme")       # passes the pre-check, blocks on index
                s.commit()
                outcome["second"] = 201
            except ledger_service.LedgerNameTaken:
                s.rollback()
                outcome["second"] = 409

    t = threading.Thread(target=second)
    t.start()
    time.sleep(0.5)                       # let it reach the index wait
    first.commit()
    first.close()
    t.join(10)
    assert outcome == {"second": 409}
    with factory() as s, s.begin():
        set_rls_context(s, org_id, co_id)
        names = [x.name for x in repo.SqlLedgerRepo(s).list_for_company(co_id)
                 if x.name.lower() == "acme"]
    assert names == ["Acme"]
    engine.dispose()
