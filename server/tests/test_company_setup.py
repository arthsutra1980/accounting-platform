"""Plan 0010 BE5 — a company is created with its masters + first FY (K3), and
FYs are contiguous (K5)."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain import coa
from app.services import company_setup
from test_accounting_api import _signin

K3_FY_KEYS = {"id", "start_date", "end_date", "label", "status"}


def _org(client):
    _signin(client, "admin", "admin@x.com")
    return client.post("/api/v1/orgs", json={"name": "Firm"}).json()["org"]["id"]


def _counts(org_id, company_id):
    from app import deps
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        return {t: s.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                for t in ("financial_years", "financial_periods",
                          "account_groups", "ledgers", "voucher_types")}


def test_create_company_yields_fy_periods_and_coa(client):
    org_id = _org(client)
    r = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Sunrise", "state_code": "27",
                          "fy_start": "2025-04-01"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"company", "active_company_id", "financial_year"}
    fy = body["financial_year"]
    assert set(fy) == K3_FY_KEYS
    assert (fy["start_date"], fy["end_date"], fy["label"], fy["status"]) == (
        "2025-04-01", "2026-03-31", "FY 2025-26", "open")
    company_id = body["company"]["id"]
    assert _counts(org_id, company_id) == {
        "financial_years": 1, "financial_periods": 12,
        "account_groups": len(coa.DEFAULT_GROUPS),
        "ledgers": len(coa.SYSTEM_LEDGERS),
        "voucher_types": len(coa.DEFAULT_VOUCHER_TYPES)}
    periods = client.get(f"/api/v1/financial-years/{fy['id']}/periods")
    if periods.status_code == 200:          # K6 lands in BE6
        assert [p["status"] for p in periods.json()["periods"]] == ["open"] * 12
    # usable at once: books ready, Cash ledger exists
    assert client.get("/api/v1/company").json()["books"]["ready"] is True


def test_default_fy_is_the_current_indian_fy(client):
    org_id = _org(client)                         # test clock = 2026-12-01
    r = client.post(f"/api/v1/orgs/{org_id}/companies", json={"name": "Co", "state_code": "27"})
    fy = r.json()["financial_year"]
    assert (fy["start_date"], fy["end_date"], fy["label"]) == (
        "2026-04-01", "2027-03-31", "FY 2026-27")
    assert r.json()["company"]["fy_start"] == "2026-04-01"


@pytest.mark.parametrize("on,expected", [
    (date(2026, 12, 1), date(2026, 4, 1)), (date(2027, 3, 31), date(2026, 4, 1)),
    (date(2027, 4, 1), date(2027, 4, 1))])
def test_default_fy_start(on, expected):
    assert company_setup.default_fy_start(on) == expected


def test_fy_end_and_label_for_a_january_start():
    s = date(2026, 1, 1)
    assert company_setup.fy_end(s) == date(2026, 12, 31)
    assert company_setup.fy_label(date(2099, 4, 1)) == "FY 2099-00"


@pytest.mark.parametrize("fy_start", ["2026-04-15", "not-a-date"])
def test_fy_start_not_first_of_month_is_422_and_writes_nothing(client, fy_start):
    org_id = _org(client)
    r = client.post(f"/api/v1/orgs/{org_id}/companies",
                    json={"name": "Co", "state_code": "27",
                          "fy_start": fy_start})
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str)
    from app import deps
    with deps.get_engine().connect() as c:
        assert c.execute(text("SELECT count(*) FROM companies")).scalar() == 0


def test_failure_rolls_back_the_company(client, monkeypatch):
    org_id = _org(client)

    def boom(**_kw):
        raise RuntimeError("seed failed")
    monkeypatch.setattr(company_setup.masters_seed, "seed_company_masters", boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/orgs/{org_id}/companies", json={"name": "Co", "state_code": "27"})
    from app import deps
    with deps.get_engine().connect() as c:
        assert c.execute(text("SELECT count(*) FROM companies")).scalar() == 0


def test_fy_create_must_be_contiguous(client):
    org_id = _org(client)
    client.post(f"/api/v1/orgs/{org_id}/companies", json={"name": "Co", "state_code": "27"})

    def post(start, end, label):
        return client.post("/api/v1/financial-years", json={
            "start_date": start, "end_date": end, "label": label})
    gap = post("2027-05-01", "2028-04-30", "gap")
    overlap = post("2026-10-01", "2027-09-30", "overlap")
    for r in (gap, overlap):
        assert r.status_code == 422, r.text
        assert "2027-04-01" in r.json()["detail"]
    ok = post("2027-04-01", "2028-03-31", "FY 2027-28")
    assert ok.status_code == 201, ok.text
