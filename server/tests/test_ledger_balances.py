"""Plan 0011 BE4 — per-ledger opening / closing nets + usage flags.

Data is built over the API (committed), then the service is read in a separate
session under the company's RLS context, exactly as a route would.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.services import ledger_balances as lb
from test_accounting_api import _journal_type, _ledgers_by_code
from test_fy_routes import _close, _env, _next_fy, _regen, _unlock_april
from test_opening_balances import _books, _lines, _put


@contextmanager
def _session(engine, org_id, company_id):
    s = make_session_factory(engine)()
    try:
        with s.begin():
            set_rls_context(s, uuid.UUID(str(org_id)), uuid.UUID(str(company_id)))
            yield s
    finally:
        s.close()


def _figs(engine, org_id, company_id, fy_id):
    with _session(engine, org_id, company_id) as s:
        out = lb.figures(repo.SqlLedgerEntryRepo(s), uuid.UUID(fy_id))
        return {str(k): (str(v.opening_net), str(v.closing_net))
                for k, v in out.items()}


def _usage(engine, org_id, company_id):
    with _session(engine, org_id, company_id) as s:
        return {str(k): (u.has_entries, u.has_lines) for k, u in
                lb.usage(repo.SqlLedgerRepo(s),
                         uuid.UUID(str(company_id))).items()}


def _journal(client, fy, date, dr, cr, amount, post=True):
    r = client.post("/api/v1/vouchers", json={
        "fy_id": fy, "voucher_type_id": _journal_type(client), "date": date,
        "lines": [{"ledger_id": dr, "debit": amount},
                  {"ledger_id": cr, "credit": amount}]})
    assert r.status_code == 201, r.text
    vid = r.json()["voucher"]["id"]
    if post:
        assert client.post(f"/api/v1/vouchers/{vid}/post").status_code == 200
    return vid


def _make_ledger(engine, org_id, company_id, name, group):
    with _session(engine, org_id, company_id) as s:
        g = repo.SqlAccountGroupRepo(s).find_by_name(uuid.UUID(company_id), group)
        return str(repo.SqlLedgerRepo(s).create(
            org_id=uuid.UUID(org_id), company_id=uuid.UUID(company_id),
            account_group_id=g.id, name=name).id)


def _tb_nets(client, fy):
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy}).json()[
        "trial_balance"]
    assert tb["balanced"]
    return {ln["ledger_id"]: str(Decimal(ln["debit"]) - Decimal(ln["credit"]))
            for ln in tb["lines"]}


def _closing(figs):
    return {k: c for k, (_o, c) in figs.items() if Decimal(c) != 0}


def test_manual_opening_movement_and_regenerated_opening(client, engine):
    org, co, fy, ids = _books(client)
    assert _put(client, fy, _lines(ids)).status_code == 200
    _journal(client, fy, "2026-12-01", ids["rent"], ids["hdfc"], "25000.00")

    f = _figs(engine, org, co, fy)
    assert f[ids["cash"]] == ("50000.00", "50000.00")
    assert f[ids["hdfc"]] == ("20000.00", "-5000.00")
    assert f[ids["acme"]] == ("10000.00", "10000.00")
    assert f[ids["retained"]] == ("-75000.00", "-75000.00")
    assert f[ids["diff"]] == ("-5000.00", "-5000.00")
    assert f[ids["rent"]] == ("0.00", "25000.00")
    assert _closing(f) == _tb_nets(client, fy)

    # edit the opening = cancel + post anew: only the new amounts count
    lines = _lines(ids, capital="85000.00")
    lines[0] = {**lines[0], "debit": "60000.00"}
    assert _put(client, fy, lines).status_code == 200
    f = _figs(engine, org, co, fy)
    assert f[ids["cash"]] == ("60000.00", "60000.00")
    assert f[ids["retained"]] == ("-85000.00", "-85000.00")
    assert f[ids["hdfc"]] == ("20000.00", "-5000.00")
    assert _closing(f) == _tb_nets(client, fy)


def test_fy_close_opening_income_and_regeneration(client, engine):
    env = _env(client)          # prior: 1000 Dr Debtors / Cr Output CGST
    org, co, prior, new = env["org"], env["company"], env["prior"], env["new"]
    led = _ledgers_by_code(client)
    income = _make_ledger(engine, org, co, "Commission", "Indirect Incomes")
    _journal(client, prior, "2026-06-01", led["SUNDRY_DEBTORS"], income, "400.00")
    assert _close(client, prior, new).status_code == 200

    f2 = _figs(engine, org, co, new)
    assert f2[led["SUNDRY_DEBTORS"]] == ("1400.00", "1400.00")
    assert income not in f2                         # P&L opens FY2 at 0
    assert f2[led["RETAINED_EARNINGS"]] == ("-400.00", "-400.00")
    assert _closing(f2) == _tb_nets(client, new)
    assert _closing(_figs(engine, org, co, prior)) == _tb_nets(client, prior)

    # entries only in another FY still count as "used"
    assert _usage(engine, org, co)[income] == (True, True)

    # adjust the prior year, regenerate: cancelled pair nets to 0
    assert _unlock_april(client, prior).status_code == 200
    _journal(client, prior, "2026-04-20", led["SUNDRY_DEBTORS"], income, "100.00")
    assert _regen(client, prior, new).status_code == 200
    f2 = _figs(engine, org, co, new)
    assert f2[led["SUNDRY_DEBTORS"]] == ("1500.00", "1500.00")
    assert f2[led["RETAINED_EARNINGS"]] == ("-500.00", "-500.00")
    assert _closing(f2) == _tb_nets(client, new)


def test_usage_flags(client, engine):
    org, co, fy, ids = _books(client)
    unused = ids["rent"]
    draft_only = _make_ledger(engine, org, co, "Furniture", "Fixed Assets")
    _journal(client, fy, "2026-05-01", draft_only, ids["cash"], "10.00",
             post=False)
    _journal(client, fy, "2026-05-02", ids["acme"], ids["hdfc"], "10.00")
    u = _usage(engine, org, co)
    assert u[unused] == (False, False)
    assert u[draft_only] == (False, True)            # can move, can't delete
    assert u[ids["hdfc"]] == (True, True)
    assert draft_only not in _figs(engine, org, co, fy)
    # a ledger never posted is absent from figures (= zero)
    assert unused not in _figs(engine, org, co, fy)


def test_resolve_fy(client, engine):
    org, co, fy, _ids = _books(client)
    with _session(engine, org, co) as s:
        fys = repo.SqlFinancialYearRepo(s)
        assert str(lb.resolve_fy(fys, uuid.UUID(co), None).id) == fy
        assert str(lb.resolve_fy(fys, uuid.UUID(co), uuid.UUID(fy)).id) == fy
        with pytest.raises(lb.FinancialYearNotFound):
            lb.resolve_fy(fys, uuid.UUID(co), uuid.uuid4())
    nxt = _next_fy(client)
    with _session(engine, org, co) as s:      # current = the one with today
        assert str(lb.resolve_fy(repo.SqlFinancialYearRepo(s),
                                 uuid.UUID(co), None).id) == fy
    assert nxt != fy


def test_resolve_fy_none(db, seed_org_company, set_tenant):
    org_id, co = seed_org_company
    set_tenant(org_id, co)
    with pytest.raises(lb.NoFinancialYear, match="no financial year yet"):
        lb.resolve_fy(repo.SqlFinancialYearRepo(db), co, None)


def test_balances_filters(client, engine):
    org, co, fy, ids = _books(client)
    assert _put(client, fy, _lines(ids)).status_code == 200
    _journal(client, fy, "2026-06-01", ids["rent"], ids["cash"], "300.00")
    _journal(client, fy, "2026-08-01", ids["rent"], ids["cash"], "200.00")
    import datetime as dt
    with _session(engine, org, co) as s:
        e = repo.SqlLedgerEntryRepo(s)
        cash = uuid.UUID(ids["cash"])
        only = {b.ledger_id: b.net for b in e.balances(
            uuid.UUID(fy), opening=False, before=dt.date(2026, 8, 1),
            ledger_ids=[cash])}
        assert only == {cash: Decimal("-300.00")}
        assert {b.ledger_id: b.net for b in e.balances(
            uuid.UUID(fy), opening=True, ledger_ids=[cash])} == {
                cash: Decimal("50000.00")}


def test_figures_and_usage_query_count_is_flat(client, engine):
    org, co, fy, ids = _books(client)
    with _session(engine, org, co) as s:
        g = repo.SqlAccountGroupRepo(s).find_by_name(uuid.UUID(co),
                                                     "Fixed Assets")
        for i in range(200):
            repo.SqlLedgerRepo(s).create(
                org_id=uuid.UUID(org), company_id=uuid.UUID(co),
                account_group_id=g.id, name=f"Asset {i:03d}")
    assert _put(client, fy, _lines(ids)).status_code == 200

    count = {"n": 0}

    def _count(*_a, **_k):
        count["n"] += 1

    with _session(engine, org, co) as s:
        event.listen(engine, "before_cursor_execute", _count)
        try:
            figs = lb.figures(repo.SqlLedgerEntryRepo(s), uuid.UUID(fy))
            use = lb.usage(repo.SqlLedgerRepo(s), uuid.UUID(co))
        finally:
            event.remove(engine, "before_cursor_execute", _count)
    assert len(use) > 200 and figs
    assert count["n"] <= 3
