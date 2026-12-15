"""Plan 0021 BE4 — the retention settings API (AC3–AC6) on the plan's fixtures:
org O (default 8), A org_admin (org-wide), W business_owner (org-wide), P
business_owner on C1 only, K accountant on C1 only; today frozen at 2026-12-15.
Needs the test Postgres."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy.orm import Session

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.services import document_retention
from test_add_company import MH_GSTIN, _create, _invited, world  # noqa: F401
from test_accounting_api import _new_client, _signin
from test_bridge_route import _document, _items, _reading
from test_upload_security import _rows

FROZEN = date(2026, 12, 15)
CO = "/api/v1/company/retention"


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(document_retention, "today", lambda: FROZEN)


def _select(client, company):
    r = client.post("/api/v1/session/active-company",
                    json={"company_id": company})
    assert r.status_code == 200, r.text


def _org_url(org, tail=""):
    return f"/api/v1/orgs/{org}/retention{tail}"


def _tenant(org, company):
    s = Session(deps.get_engine())
    s.begin()
    set_rls_context(s, uuid.UUID(org), uuid.UUID(company))
    return s


def _audit(org, company, entity_type):
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org), uuid.UUID(company))
        return repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company), entity_type=entity_type)


def _stamp(org, company, doc_id):
    [row] = [r for r in _rows(deps.get_engine(), org, company)
             if str(r.id) == doc_id]
    return row.retention_class, row.retain_until


def _add_old_fy(org, company):
    """FY 2016-17 (no route adds an earlier year, D-011)."""
    with _tenant(org, company) as s:
        repo.SqlFinancialYearRepo(s).create(
            org_id=uuid.UUID(org), company_id=uuid.UUID(company),
            start_date=date(2016, 4, 1), end_date=date(2017, 3, 31),
            label="2016-17")
        s.commit()


def _old_invoice(client, org, c1):
    """D3's document: bridged, its only voucher dated 2016-07-01."""
    _add_old_fy(org, c1)
    doc = _document(client, _reading(day="2016-07-01"))
    _items(client, doc)
    return doc


# --- AC3 + permissions --------------------------------------------------------
def test_get_company_retention_shape_and_can_edit(world):  # noqa: F811
    for who, can in (("a", True), ("w", True), ("p", False), ("k", False)):
        c = world[who]
        if who in ("a", "w"):
            _select(c, world["c1"])
        r = c.get(CO)
        assert r.status_code == 200, (who, r.text)
        assert r.json() == {
            "years": 8, "inherited": True, "org_default_years": 8,
            "choices": [8, 10, 12], "short_retention_days": 30,
            "grace_days": 7, "can_edit": can}, who


@pytest.mark.parametrize("who", ["p", "k"])
def test_a_single_company_grant_cannot_preview_or_change(world, who):  # noqa: F811
    c = world[who]
    for r in (c.post(CO + "/preview", json={"years": 10}),
              c.patch(CO, json={"years": 10})):
        assert r.status_code == 403
        assert r.json()["detail"] == "Insufficient permissions"
    org = world["org"]
    for r in (c.post(_org_url(org, "/preview"), json={"years": 10}),
              c.patch(_org_url(org), json={"years": 10})):
        assert r.status_code == 403
    assert c.get(CO).json()["years"] == 8                      # nothing moved


@pytest.mark.parametrize("who", ["a", "w"])
def test_org_wide_admin_and_owner_may_preview_and_patch(world, who):  # noqa: F811
    c = world[who]
    _select(c, world["c1"])
    pv = c.post(CO + "/preview", json={"years": 10})
    assert pv.status_code == 200, pv.text
    assert pv.json() == {"years_after": 10, "lowering": False,
                         "eligible_count": 0, "delete_not_before": "2026-12-22"}
    r = c.patch(CO, json={"years": 12})
    assert r.status_code == 200, r.text
    assert (r.json()["years"], r.json()["inherited"], r.json()["can_edit"]) == (
        12, False, True)


@pytest.mark.parametrize("who", ["a", "w"])
def test_an_org_wide_session_with_no_company_selected_is_told_to_pick(  # noqa: F811
        world, who):
    fresh = _new_client(world["a"])
    _signin(fresh, who, f"{who}@x.com")
    fresh.post("/api/v1/session/active-company", json={"company_id": None})
    active = fresh.get("/api/v1/auth/me").json()["active_company_id"]
    if active is not None:                  # an org-wide session may start on C1
        pytest.skip("this session starts with a company selected")
    r = fresh.patch(CO, json={"years": 12})
    assert r.status_code == 400
    assert r.json()["detail"] == "Select a company first"


# --- validation ----------------------------------------------------------------
@pytest.mark.parametrize("body", [
    {"years": 9}, {"years": "8"}, {"years": 8.0}, {"years": True},
    {"years": 8, "extra": 1}, {}, [], "8", {"confirm_eligible_count": 1},
    {"years": 8, "confirm_eligible_count": "1"},
    {"years": 8, "confirm_eligible_count": -1},
    {"years": 8, "confirm_eligible_count": True}])
def test_invalid_company_bodies_are_a_curated_422(world, body):  # noqa: F811
    a = world["a"]
    _select(a, world["c1"])
    r = a.patch(CO, json=body)
    assert r.status_code == 422
    assert r.json()["detail"] == (
        "Choose 8, 10 or 12 years, or the organization default.")
    assert a.post(CO + "/preview", json=body).status_code == 422


def test_preview_refuses_a_confirm_key_and_org_refuses_null(world):  # noqa: F811
    a, org = world["a"], world["org"]
    _select(a, world["c1"])
    assert a.post(CO + "/preview", json={
        "years": 8, "confirm_eligible_count": 0}).status_code == 422
    for call in (a.patch, a.post):
        url = _org_url(org) + ("/preview" if call == a.post else "")
        r = call(url, json={"years": None})
        assert r.status_code == 422
        assert r.json()["detail"] == "Choose 8, 10 or 12 years."
    assert a.patch(_org_url(org), json={"years": 9}).status_code == 422


# --- AC5: no-op, inherit, audit ---------------------------------------------------
def test_raising_audits_and_a_repeat_writes_nothing(world):  # noqa: F811
    a, org, c1 = world["a"], world["org"], world["c1"]
    r = a.patch(CO, json={"years": 10})
    assert r.status_code == 200, r.text
    assert (r.json()["years"], r.json()["inherited"]) == (10, False)
    [row] = [x for x in _audit(org, c1, "company")
             if x.action == "company.retention_update"]
    assert row.before_json == {"years": 8, "inherited": True}
    assert row.after_json == {"years": 10, "inherited": False,
                              "eligible_count": 0,
                              "delete_not_before": "2026-12-22"}
    again = a.patch(CO, json={"years": 10})
    assert again.status_code == 200 and again.json() == r.json()
    assert len([x for x in _audit(org, c1, "company")
                if x.action == "company.retention_update"]) == 1


def test_pinning_the_inherited_value_is_a_change_but_null_on_null_is_not(
        world):  # noqa: F811
    a, org, c1 = world["a"], world["org"], world["c1"]
    n = lambda: len([x for x in _audit(org, c1, "company")  # noqa: E731
                     if x.action == "company.retention_update"])
    assert a.patch(CO, json={"years": None}).status_code == 200
    assert n() == 0                                    # already inherited
    r = a.patch(CO, json={"years": 8})                 # same value, now pinned
    assert (r.json()["years"], r.json()["inherited"]) == (8, False)
    assert n() == 1
    r = a.patch(CO, json={"years": None})              # back to the default
    assert (r.json()["years"], r.json()["inherited"]) == (8, True)
    assert n() == 2


# --- D3: the lowering flow ----------------------------------------------------------
def test_d3_lowering_asks_for_confirmation_then_applies_the_grace(world):  # noqa: F811
    a, org, c1 = world["a"], world["org"], world["c1"]
    assert a.patch(CO, json={"years": 10}).status_code == 200
    doc = _old_invoice(a, org, c1)
    assert _stamp(org, c1, doc) == ("books", date(2027, 3, 31))

    pv = a.post(CO + "/preview", json={"years": None})
    assert pv.json() == {"years_after": 8, "lowering": True,
                         "eligible_count": 1, "delete_not_before": "2026-12-22"}
    assert a.post(CO + "/preview", json={"years": 12}).json()["eligible_count"] == 0

    for body in ({"years": None}, {"years": None, "confirm_eligible_count": 0},
                 {"years": None, "confirm_eligible_count": 2}):
        r = a.patch(CO, json=body)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {
            "code": "confirm_lower", "eligible_count": 1,
            "delete_not_before": "2026-12-22",
            "message": "1 stored original would become eligible for deletion "
                       "on or after 22 Dec 2026. Confirm to continue."}
    assert _stamp(org, c1, doc) == ("books", date(2027, 3, 31))        # untouched

    r = a.patch(CO, json={"years": None, "confirm_eligible_count": 1})
    assert r.status_code == 200, r.text
    assert (r.json()["years"], r.json()["inherited"]) == (8, True)
    assert _stamp(org, c1, doc) == ("books", date(2026, 12, 22))

    row = [x for x in _audit(org, c1, "company")
           if x.action == "company.retention_update"][0]          # newest first
    assert row.before_json == {"years": 10, "inherited": False}
    assert row.after_json == {"years": 8, "inherited": True,
                              "eligible_count": 1,
                              "delete_not_before": "2026-12-22"}


def test_lowering_with_nothing_eligible_needs_no_confirmation(world):  # noqa: F811
    a = world["a"]
    assert a.patch(CO, json={"years": 12}).status_code == 200
    r = a.patch(CO, json={"years": 8})
    assert r.status_code == 200 and r.json()["years"] == 8


# --- AC6: the organization default ------------------------------------------------------
def test_org_get_is_open_to_any_member_and_counts_followers(world):  # noqa: F811
    org = world["org"]
    for who, can in (("a", True), ("w", True), ("p", False), ("k", False)):
        r = world[who].get(_org_url(org))
        assert r.status_code == 200, (who, r.text)
        assert r.json() == {"years": 8, "choices": [8, 10, 12], "can_edit": can,
                            "following_companies": 1}, who
    stranger = _new_client(world["a"])
    _signin(stranger, "stranger", "stranger@x.com")
    assert stranger.get(_org_url(org)).status_code == 403


def test_org_default_change_recomputes_only_followers_and_audits_every_company(
        world):  # noqa: F811
    a, org, c1 = world["a"], world["org"], world["c1"]
    c2 = _create(a, org, {"name": "Mehra Traders",
                          "gstin": MH_GSTIN}).json()["company"]["id"]
    _select(a, c2)
    assert a.patch(CO, json={"years": 12}).status_code == 200      # C2 own value
    _select(a, c1)
    assert a.get(_org_url(org)).json()["following_companies"] == 1

    # raise the default to 12 first so the old invoice is stamped far out
    r = a.patch(_org_url(org), json={"years": 12})
    assert r.status_code == 200, r.text
    assert r.json() == {"years": 12, "choices": [8, 10, 12], "can_edit": True,
                        "following_companies": 1}
    doc = _old_invoice(a, org, c1)
    assert _stamp(org, c1, doc) == ("books", date(2029, 3, 31))

    pv = a.post(_org_url(org, "/preview"), json={"years": 8})
    assert pv.json() == {"years_after": 8, "lowering": True,
                         "eligible_count": 1, "delete_not_before": "2026-12-22"}
    r = a.patch(_org_url(org), json={"years": 8})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "confirm_lower"
    assert r.json()["detail"]["eligible_count"] == 1
    assert _stamp(org, c1, doc) == ("books", date(2029, 3, 31))

    r = a.patch(_org_url(org), json={"years": 8, "confirm_eligible_count": 1})
    assert r.status_code == 200, r.text
    assert _stamp(org, c1, doc) == ("books", date(2026, 12, 22))
    _select(a, c2)
    assert a.get(CO).json()["years"] == 12              # C2 kept its own value

    rows = {cid: [x for x in _audit(org, cid, "organization")
                  if x.action == "org.retention_update"]
            for cid in (c1, c2)}
    assert [len(v) for v in rows.values()] == [2, 2]    # one per change each
    for cid, expected_count in ((c1, 1), (c2, 0)):
        newest = rows[cid][0]
        assert newest.entity_id == uuid.UUID(org)
        assert newest.before_json == {"years": 12}
        assert newest.after_json == {"years": 8,
                                     "eligible_count": expected_count}


def test_org_patch_with_the_same_value_writes_nothing(world):  # noqa: F811
    a, org, c1 = world["a"], world["org"], world["c1"]
    r = a.patch(_org_url(org), json={"years": 8})
    assert r.status_code == 200 and r.json()["years"] == 8
    assert _audit(org, c1, "organization") == []
