"""Plan 0020 BE5 — adding a company after onboarding (AC1–AC3 fixtures).

Org O: A = org_admin (org-wide), W = business_owner (org-wide), P =
business_owner on C1 only, K = accountant on C1 only. C1 = Sunrise Electronics.
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy.orm import Session

from test_accounting_api import _new_client, _signin

C1_GSTIN = "21AAAHN9743B1ZL"      # Odisha
MH_GSTIN = "27AAPFU0939F1ZV"      # Maharashtra
ME = "/api/v1/auth/me"


def _create(client, org, body):
    return client.post(f"/api/v1/orgs/{org}/companies", json=body)


def _invited(a, org, sub, grant):
    email = f"{sub}@x.com"
    r = a.post(f"/api/v1/orgs/{org}/invitations",
               json={"email": email, "grants": [grant]})
    assert r.status_code == 201, r.text
    other = _new_client(a)
    _signin(other, sub, email)
    return other


@pytest.fixture()
def world(client):
    _signin(client, "a", "a@x.com")
    org = client.post("/api/v1/orgs", json={
        "name": "Mehra & Co", "org_type": "ca_firm"}).json()["org"]["id"]
    r = _create(client, org, {"name": "Sunrise Electronics", "gstin": C1_GSTIN})
    assert r.status_code == 201, r.text
    c1 = r.json()["company"]["id"]
    return {
        "a": client, "org": org, "c1": c1,
        "w": _invited(client, org, "w",
                      {"company_id": None, "role": "business_owner"}),
        "p": _invited(client, org, "p",
                      {"company_id": c1, "role": "business_owner"}),
        "k": _invited(client, org, "k",
                      {"company_id": c1, "role": "accountant"}),
    }


def _audit_rows(org, company):
    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org), uuid.UUID(company))
        return repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company), entity_type="company")


def _names(client):
    return [c["name"] for c in client.get(ME).json()["companies"]]


# --- AC1 create --------------------------------------------------------------
def test_admin_creates_from_a_gstin_with_derived_defaults_and_audit(world):
    a, org = world["a"], world["org"]
    r = _create(a, org, {"name": "Mehra Traders", "gstin": MH_GSTIN})
    assert r.status_code == 201, r.text
    body = r.json()
    c = body["company"]
    assert (c["state_code"], c["pan"], c["registration_type"],
            c["gst_filing_frequency"], c["stock_enabled"], c["fy_start"]) == (
        "27", "AAPFU0939F", "Regular", "monthly", True, "2026-04-01")
    assert body["financial_year"]["start_date"] == "2026-04-01"
    assert body["active_company_id"] == c["id"]
    assert a.get(ME).json()["active_company_id"] == c["id"]

    [row] = _audit_rows(org, c["id"])
    assert row.action == "company.create" and row.before_json is None
    assert row.after_json["name"] == "Mehra Traders"
    assert row.after_json["gstin"] == MH_GSTIN


def test_org_wide_owner_creates_an_unregistered_company(world):
    r = _create(world["w"], world["org"],
                {"name": "Kiran Stores", "state_code": "29"})
    assert r.status_code == 201, r.text
    c = r.json()["company"]
    assert (c["registration_type"], c["gstin"], c["pan"], c["state_code"]) == (
        "Unregistered", "", "", "29")


def test_every_field_is_stored(world):
    r = _create(world["a"], world["org"], {
        "name": " Full House ", "gstin": " 27aapfu0939f1zv ",
        "pan": "aapfu0939f", "registration_type": "Composition",
        "gst_filing_frequency": " quarterly ", "stock_enabled": False,
        "fy_start": "2025-04-01", "address": " MG Road ",
        "pincode": "400001"})
    assert r.status_code == 201, r.text
    c = r.json()["company"]
    assert (c["name"], c["gstin"], c["registration_type"],
            c["gst_filing_frequency"], c["stock_enabled"], c["fy_start"],
            c["address"], c["pincode"]) == (
        "Full House", MH_GSTIN, "Composition", "quarterly", False,
        "2025-04-01", "MG Road", "400001")


@pytest.mark.parametrize("who", ["p", "k"])
def test_a_single_company_grant_cannot_add_companies(world, who):
    r = _create(world[who], world["org"], {"name": "X", "state_code": "21"})
    assert r.status_code == 403
    assert r.json()["detail"] == "Insufficient permissions"


def test_an_org_the_caller_is_not_in_is_403(world):
    r = _create(world["a"], uuid.uuid4(), {"name": "X", "state_code": "21"})
    assert r.status_code == 403
    assert r.json()["detail"] == "Insufficient permissions"


@pytest.mark.parametrize("body,detail", [
    ({"name": "X"},
     "Choose the company's state — there is no GSTIN to read it from."),
    ({"name": "X", "gstin": MH_GSTIN, "state_code": "21"},
     "state_code '21' conflicts with the GSTIN, which is registered in "
     "state 27"),
    ({"name": "X", "registration_type": "Regular", "state_code": "21"},
     "A Regular or Composition registration needs a GSTIN."),
    ({"name": "X", "registration_type": "Composition", "state_code": "21"},
     "A Regular or Composition registration needs a GSTIN."),
    ({"name": "X", "gstin": MH_GSTIN, "registration_type": "Unregistered"},
     "An Unregistered company has no GSTIN — clear it or pick "
     "Regular/Composition."),
    ({"name": "X", "gstin": MH_GSTIN, "pan": "ABCDE1234F"},
     "PAN does not match the GSTIN (characters 3–12)."),
    ({"name": "X", "state_code": "21", "foo": 1},
     "unknown field(s): foo; accepted fields are name, gstin, state_code, "
     "pan, registration_type, address, pincode, stock_enabled, "
     "gst_filing_frequency, fy_start"),
    ({"name": "X", "state_code": "21", "fy_start": "2026-04-15"},
     "fy_start must be the 1st of a month"),
    ({"name": "X", "state_code": "21", "fy_start": 2026},
     "fy_start must be a string"),
    ({"state_code": "21"}, "name must not be blank"),
    ({"name": "x" * 201, "state_code": "21"},
     "name must be at most 200 characters"),
    ({"name": "X", "state_code": "98"},
     "state_code '98' is not a valid 2-digit GST state code"),
    ({"name": "X", "state_code": "21", "stock_enabled": "yes"},
     "stock_enabled must be true or false"),
    ({"name": "X", "state_code": "21", "gst_filing_frequency": "yearly"},
     "gst_filing_frequency must be one of monthly, quarterly"),
    ({"name": "X", "state_code": "21", "address": "a" * 501},
     "address must be at most 500 characters"),
    ({"name": "X", "state_code": "21", "pincode": "123"},
     "pincode must be 6 digits"),
])
def test_invalid_bodies_are_422_with_a_string_detail(world, body, detail):
    r = _create(world["a"], world["org"], body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == detail
    assert _names(world["a"]) == ["Sunrise Electronics"]


def test_a_bad_checksum_gstin_is_422(world):
    r = _create(world["a"], world["org"],
                {"name": "X", "gstin": "27AAPFU0939F1ZA"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"].startswith("gstin: ")


# --- duplicates --------------------------------------------------------------
def test_duplicate_name_is_409_ignoring_case_and_spaces(world):
    r = _create(world["a"], world["org"],
                {"name": " SUNRISE electronics ", "state_code": "21"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == (
        'A company named "SUNRISE electronics" already exists in this '
        "organization.")


def test_duplicate_gstin_is_409(world):
    r = _create(world["a"], world["org"], {"name": "X", "gstin": C1_GSTIN})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == (
        f"A company with GSTIN {C1_GSTIN} already exists in this "
        "organization.")


def test_another_org_may_reuse_the_name_and_gstin(world):
    other = _new_client(world["a"])
    _signin(other, "other", "other@x.com")
    org = other.post("/api/v1/orgs", json={"name": "Rival"}).json()["org"]["id"]
    r = _create(other, org, {"name": "Sunrise Electronics", "gstin": C1_GSTIN})
    assert r.status_code == 201, r.text


def test_rename_onto_another_companys_name_is_409(world):
    a = world["a"]
    assert _create(a, world["org"], {"name": "Kiran Stores",
                                     "state_code": "29"}).status_code == 201
    r = a.patch("/api/v1/company", json={"name": "sunrise electronics "})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == (
        'A company named "sunrise electronics" already exists in this '
        "organization.")
    r = a.patch("/api/v1/company", json={"name": "KIRAN STORES"})   # own name
    assert r.status_code == 200, r.text
    assert r.json()["company"]["name"] == "KIRAN STORES"


# --- AC3 /auth/me ------------------------------------------------------------
def test_me_lists_only_the_companies_the_caller_can_open(world):
    a, org = world["a"], world["org"]
    assert _create(a, org, {"name": "Mehra Traders",
                            "gstin": MH_GSTIN}).status_code == 201
    everything = ["Mehra Traders", "Sunrise Electronics"]
    assert _names(a) == everything
    assert _names(world["w"]) == everything
    assert _names(world["p"]) == ["Sunrise Electronics"]
    assert _names(world["k"]) == ["Sunrise Electronics"]

    [c] = world["k"].get(ME).json()["companies"]
    assert c["id"] == world["c1"]
    assert (c["registration_type"], c["gst_filing_frequency"]) == (
        "Regular", "monthly")


def test_fy_default_follows_the_clock(world, monkeypatch):
    from app.services import company_setup
    monkeypatch.setattr(company_setup, "today", lambda: date(2027, 3, 31))
    r = _create(world["a"], world["org"],
                {"name": "Year End", "state_code": "21", "fy_start": None})
    assert r.status_code == 201, r.text
    assert r.json()["company"]["fy_start"] == "2026-04-01"
