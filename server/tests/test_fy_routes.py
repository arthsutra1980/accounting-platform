"""Plan 0005 D2 — final FY lock + opening regeneration over ``/api/v1``.

  * D2.1 — ``POST /financial-years/{id}/lock`` (``fy:finalize``): confirmation +
    reason, nothing posts into a locked year, the audit row names who and why.
  * D2.2 — ``POST /financial-years/{id}/regenerate-opening``: a no-op when the
    balances are unchanged, a fresh opening when they are not.
  * D2.3 — a financial year outside the active company is 404 in every
    position; a refused state or posting is 409.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import coa
from app.services import authz
from test_accounting_api import (GSTIN_B, _balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code, _new_client,
                                 _org_company, _signin)

WHY = "audit signed off"


def _next_fy(client, start="2027-04-01", end="2028-03-31", label="2027-28"):
    r = client.post("/api/v1/financial-years",
                    json={"start_date": start, "end_date": end, "label": label})
    assert r.status_code == 201, r.text
    return r.json()["financial_year"]["id"]


def _draft(client, fy_id, amount="1000.00"):
    r = client.post("/api/v1/vouchers", json=_balanced_draft_body(
        fy_id, _journal_type(client), _ledgers_by_code(client), amount))
    assert r.status_code == 201, r.text
    return r.json()["voucher"]["id"]


def _post(client, voucher_id):
    return client.post(f"/api/v1/vouchers/{voucher_id}/post")


def _env(client):
    """Company A with a posted prior year (1000 Dr Debtors / Cr Output CGST) and
    the following year."""
    org_id, company_id = _org_company(client)
    prior = _create_fy(client)
    assert _post(client, _draft(client, prior)).status_code == 200
    return {"org": org_id, "company": company_id, "prior": prior,
            "new": _next_fy(client)}


def _close(client, prior, new):
    return client.post(f"/api/v1/financial-years/{prior}/close",
                       json={"new_fy_id": new})


def _regen(client, prior, new, reason=WHY):
    return client.post(f"/api/v1/financial-years/{prior}/regenerate-opening",
                       json={"new_fy_id": new, "reason": reason})


def _lock(client, fy_id, reason=WHY, label="FY 2026-27"):
    return client.post(f"/api/v1/financial-years/{fy_id}/lock",
                       json={"confirm_label": label, "reason": reason})


def _unlock_april(client, fy_id):
    return client.post(f"/api/v1/financial-years/{fy_id}/periods/1/unlock",
                       json={})


def _closed_env(client):
    env = _env(client)
    r = _close(client, env["prior"], env["new"])
    assert r.status_code == 200, r.text
    env["opening"] = r.json()["opening_voucher"]["id"]
    return env


def _read(engine, env, fn):
    """Read committed rows under company A's RLS context."""
    session = make_session_factory(engine)()
    try:
        with session.begin():
            set_rls_context(session, uuid.UUID(env["org"]),
                            uuid.UUID(env["company"]))
            return fn(session)
    finally:
        session.close()


def _books(engine, env):
    """Everything a refused or no-op call must leave untouched."""
    def fn(s):
        return tuple(
            tuple(tuple(r) for r in s.execute(text(sql)))
            for sql in (
                "SELECT id, status, number FROM vouchers ORDER BY id",
                "SELECT id FROM ledger_entries ORDER BY id",
                "SELECT id, last_number FROM voucher_number_sequences "
                "ORDER BY id",
                "SELECT id, status FROM financial_years ORDER BY id",
                "SELECT id FROM audit_logs ORDER BY id"))
    return _read(engine, env, fn)


def _audit_rows(engine, env, action):
    return _read(engine, env, lambda s: [
        a for a in repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(env["company"])) if a.action == action])


def _user_id(engine, email):
    with engine.connect() as conn:
        return conn.execute(text("SELECT id FROM users WHERE email = :e"),
                            {"e": email}).scalar_one()


def _net(client, fy_id, code=coa.CODE_SUNDRY_DEBTORS):
    tb = client.get("/api/v1/trial-balance",
                    params={"fy_id": fy_id}).json()["trial_balance"]
    assert tb["balanced"] is True
    return next(((ln["debit"], ln["credit"]) for ln in tb["lines"]
                 if ln["code"] == code), None)


# --- D2.1: final lock --------------------------------------------------------
@pytest.mark.parametrize("payload", [
    {"confirm_label": "FY 2026-27", "reason": ""},
    {"confirm_label": "FY 2026-27", "reason": "          "},
    {"confirm_label": "FY 2026-27", "reason": "  ok  "},
    {"confirm_label": "FY 2026-27"},
    {"reason": WHY},
    {"confirm_label": "2025-26", "reason": WHY},
])
def test_lock_needs_a_reason_and_the_matching_label(client, engine, payload):
    env = _closed_env(client)
    before = _books(engine, env)
    r = client.post(f"/api/v1/financial-years/{env['prior']}/lock",
                    json=payload)
    assert r.status_code == 422, r.text
    assert _books(engine, env) == before


def test_lock_records_reason_and_actor_and_blocks_posting(client, engine):
    env = _env(client)
    late = _draft(client, env["prior"], "50.00")     # captured before close
    assert _close(client, env["prior"], env["new"]).status_code == 200

    r = _lock(client, env["prior"], reason=f"  {WHY}  ")
    assert r.status_code == 200, r.text
    assert r.json()["financial_year"]["status"] == "locked"

    before = _books(engine, env)
    assert _post(client, late).status_code == 409
    assert _unlock_april(client, env["prior"]).status_code == 409
    assert _post(client, late).status_code == 409
    assert _books(engine, env) == before

    [row] = _audit_rows(engine, env, "fy.lock")
    assert row.reason == WHY
    assert row.actor_user_id == _user_id(engine, "admin@x.com")
    assert str(row.entity_id) == env["prior"]


def test_lock_refuses_a_year_that_is_not_closed(client, engine):
    env = _env(client)
    assert _lock(client, env["prior"]).status_code == 409      # still open
    assert _close(client, env["prior"], env["new"]).status_code == 200
    assert _lock(client, env["prior"]).status_code == 200
    assert _lock(client, env["prior"]).status_code == 409      # already locked
    assert len(_audit_rows(engine, env, "fy.lock")) == 1


# --- D2.2: regenerate the opening ---------------------------------------------
def test_regenerate_with_unchanged_balances_is_a_no_op(client, engine):
    env = _closed_env(client)
    before = _books(engine, env)
    for _ in range(3):
        r = _regen(client, env["prior"], env["new"])
        assert r.status_code == 200, r.text
        assert r.json()["opening_voucher"]["id"] == env["opening"]
    assert _books(engine, env) == before
    assert _net(client, env["new"]) == ("1000.00", "0.00")


def test_regenerate_after_an_adjustment_replaces_the_opening(client, engine):
    env = _closed_env(client)
    assert _unlock_april(client, env["prior"]).status_code == 200
    assert _post(client, _draft(client, env["prior"], "100.00")
                 ).status_code == 200

    r = _regen(client, env["prior"], env["new"])
    assert r.status_code == 200, r.text
    fresh = r.json()["opening_voucher"]
    assert fresh["id"] != env["opening"] and fresh["status"] == "posted"
    assert _net(client, env["new"]) == ("1100.00", "0.00")
    stale = client.get(f"/api/v1/vouchers/{env['opening']}").json()["voucher"]
    assert stale["status"] == "cancelled"

    [row] = _audit_rows(engine, env, "fy.opening.regenerate")
    assert row.reason == WHY
    assert row.actor_user_id == _user_id(engine, "admin@x.com")
    assert row.before_json == {"opening_voucher_id": env["opening"]}
    assert row.after_json == {"opening_voucher_id": fresh["id"]}
    # the internal cancel adds no audit row of its own
    assert _audit_rows(engine, env, "voucher.cancel") == []

    # a repeat is a no-op: same voucher, no doubled ledger entries
    before = _books(engine, env)
    again = _regen(client, env["prior"], env["new"])
    assert again.json()["opening_voucher"]["id"] == fresh["id"]
    assert _books(engine, env) == before


def test_regenerate_when_nothing_is_left_to_carry(client, engine):
    env = _closed_env(client)
    assert _unlock_april(client, env["prior"]).status_code == 200
    original = next(
        v for v in client.get("/api/v1/vouchers").json()["vouchers"]
        if v["fy_id"] == env["prior"])
    assert client.post(f"/api/v1/vouchers/{original['id']}/cancel",
                       json={"reason": WHY}).status_code == 200

    r = _regen(client, env["prior"], env["new"])
    assert r.status_code == 200, r.text
    assert r.json()["opening_voucher"] is None
    assert _net(client, env["new"]) in (None, ("0.00", "0.00"))

    before = _books(engine, env)
    assert _regen(client, env["prior"], env["new"]
                  ).json()["opening_voucher"] is None
    assert _books(engine, env) == before


def test_regenerate_needs_a_reason(client, engine):
    env = _closed_env(client)
    for reason in ("", "     ", "x"):
        assert _regen(client, env["prior"], env["new"], reason
                      ).status_code == 422
    assert client.post(
        f"/api/v1/financial-years/{env['prior']}/regenerate-opening",
        json={"new_fy_id": env["new"]}).status_code == 422


def test_regenerate_refused_states(client, engine):
    env = _env(client)
    assert _regen(client, env["prior"], env["new"]).status_code == 409  # open
    assert _close(client, env["prior"], env["new"]).status_code == 200
    assert _lock(client, env["prior"]).status_code == 200
    assert _regen(client, env["prior"], env["new"]).status_code == 409  # locked


def test_regenerate_only_into_the_following_year(client, engine):
    """Any other target would receive a second copy of the balances — worst case
    the prior year itself, while a month is unlocked for an adjustment."""
    env = _closed_env(client)
    later = _next_fy(client, "2028-04-01", "2029-03-31", "2028-29")
    assert _unlock_april(client, env["prior"]).status_code == 200
    before = _books(engine, env)
    for target in (env["prior"], later):
        assert _regen(client, env["prior"], target).status_code == 409
    assert _books(engine, env) == before


def test_regenerate_into_a_locked_month_is_409_and_writes_nothing(client,
                                                                  engine):
    env = _closed_env(client)
    assert _unlock_april(client, env["prior"]).status_code == 200
    assert _post(client, _draft(client, env["prior"], "100.00")
                 ).status_code == 200
    assert client.post(f"/api/v1/financial-years/{env['new']}/periods/1/lock",
                       json={}).status_code == 200
    before = _books(engine, env)
    r = _regen(client, env["prior"], env["new"])
    assert r.status_code == 409, r.text
    assert _books(engine, env) == before


# --- D2.3: not found vs refused ----------------------------------------------
@pytest.mark.parametrize("closed", [False, True])
def test_another_companys_year_is_404_in_every_position(client, engine,
                                                        closed):
    """404 whatever state company A's own year is in."""
    env = _closed_env(client) if closed else _env(client)
    client.post(f"/api/v1/orgs/{env['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    fy_b = _create_fy(client)                     # active company is now B
    assert client.post("/api/v1/session/active-company",
                       json={"company_id": env["company"]}
                       ).status_code == 200

    before = _books(engine, env)
    for foreign in (fy_b, str(uuid.uuid4())):
        for response in (
                _lock(client, foreign),
                _close(client, foreign, env["new"]),
                _close(client, env["prior"], foreign),
                _regen(client, foreign, env["new"]),
                _regen(client, env["prior"], foreign)):
            assert response.status_code == 404, (response.request.url,
                                                 response.text)
    assert _books(engine, env) == before


def test_close_refusals_are_409(client, engine):
    env = _env(client)
    # the target's opening month is locked → PeriodLocked, nothing written
    assert client.post(f"/api/v1/financial-years/{env['new']}/periods/1/lock",
                       json={}).status_code == 200
    before = _books(engine, env)
    r = _close(client, env["prior"], env["new"])
    assert r.status_code == 409, r.text
    assert _books(engine, env) == before
    # closing a year into itself is refused too
    r = _close(client, env["prior"], env["prior"])
    assert r.status_code == 409, r.text
    assert "immediately follow" in r.json()["detail"]
    assert _books(engine, env) == before

    assert client.post(f"/api/v1/financial-years/{env['new']}/periods/1/unlock",
                       json={}).status_code == 200
    assert _close(client, env["prior"], env["new"]).status_code == 200
    assert _close(client, env["prior"], env["new"]).status_code == 409


# --- authz -------------------------------------------------------------------
@pytest.mark.parametrize("role,lock_status,regen_status", [
    ("accountant", 403, 403),
    ("auditor", 403, 403),
    ("data_entry_operator", 403, 403),
    ("business_owner", 403, 200),
    ("finance_manager", 403, 200),
    ("ca_professional", 200, 200),
])
def test_route_permissions(client, role, lock_status, regen_status):
    env = _closed_env(client)
    client.post(f"/api/v1/orgs/{env['org']}/invitations",
                json={"email": "worker@x.com",
                      "grants": [{"company_id": env["company"],
                                  "role": role}]})
    worker = _new_client(client)
    _signin(worker, "worker", "worker@x.com")

    assert _regen(worker, env["prior"], env["new"]
                  ).status_code == regen_status
    assert _lock(worker, env["prior"]).status_code == lock_status


def test_new_routes_require_authentication(client):
    anon = TestClient(client.app, follow_redirects=False)
    fy, other = str(uuid.uuid4()), str(uuid.uuid4())
    assert _lock(anon, fy).status_code == 401
    assert _regen(anon, fy, other).status_code == 401


def test_only_admins_and_ca_hold_fy_finalize():
    holders = {role for role, perms in authz.ROLE_PERMISSIONS.items()
               if authz.FY_FINALIZE in perms}
    assert holders == {"platform_admin", "org_admin", "ca_professional"}
