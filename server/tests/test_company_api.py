"""Plan 0010 BE4 — GET /company (K1) + PATCH /company (K2)."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy.orm import Session

from app.ports import dto
from app.services.company import books_status
from test_accounting_api import (_balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code, _new_client,
                                 _org_company, _signin)

GSTIN_MH = "27AAAAA0000A1Z2"      # valid checksum (Maharashtra)
GSTIN_KA = "29BBBBB0000B1ZP"      # valid checksum (Karnataka)
K1_COMPANY_KEYS = {"id", "org_id", "name", "gstin", "state_code", "pan",
                   "registration_type", "address", "pincode", "stock_enabled",
                   "fy_start", "has_posted_vouchers",
                   "gst_filing_frequency"}
K1_BOOKS_KEYS = {"ready", "current_fy_id", "earliest_fy_id"}


def _patch(client, body):
    return client.patch("/api/v1/company", json=body)


def _post_one_voucher(client, fy):
    led = _ledgers_by_code(client)
    v = client.post("/api/v1/vouchers", json=_balanced_draft_body(
        fy, _journal_type(client), led)).json()["voucher"]
    r = client.post(f"/api/v1/vouchers/{v['id']}/post")
    assert r.status_code == 200, r.text


def test_get_company_shape_and_books(client):
    _org_company(client, gstin=GSTIN_MH)
    fy = _create_fy(client)
    body = client.get("/api/v1/company").json()
    assert set(body) == {"company", "books"}
    assert set(body["company"]) == K1_COMPANY_KEYS
    assert set(body["books"]) == K1_BOOKS_KEYS
    assert body["company"]["has_posted_vouchers"] is False
    assert body["books"]["ready"] is True
    assert body["books"]["earliest_fy_id"] == fy
    _post_one_voucher(client, fy)
    assert client.get("/api/v1/company").json()["company"][
        "has_posted_vouchers"] is True


def test_books_status_rules():
    org, co = uuid.uuid4(), uuid.uuid4()

    def fy(y, status="open"):
        return dto.FinancialYear(id=uuid.uuid4(), org_id=org, company_id=co,
                                 start_date=date(y, 4, 1),
                                 end_date=date(y + 1, 3, 31),
                                 label=f"FY {y}", status=status)
    assert books_status([], date(2026, 12, 1)) == {
        "ready": False, "current_fy_id": None, "earliest_fy_id": None}
    a, b = fy(2025, "closed"), fy(2026)
    s = books_status([b, a], date(2026, 12, 1))
    assert s == {"ready": True, "current_fy_id": str(b.id),
                 "earliest_fy_id": str(a.id)}
    # today outside every open FY → latest open FY
    c = fy(2027)
    assert books_status([a, b, c], date(2030, 1, 1))["current_fy_id"] == str(c.id)
    # no open FY → null
    assert books_status([a], date(2026, 1, 1))["current_fy_id"] is None


def test_patch_fields_and_gstin_derives_state(client):
    _org_company(client, gstin=GSTIN_MH)
    r = _patch(client, {"name": " Sunrise ", "pan": "aaaaa0000a",
                        "address": "MG Road", "pincode": "560001",
                        "registration_type": "Composition"})
    assert r.status_code == 200, r.text
    c = r.json()["company"]
    assert set(c) == K1_COMPANY_KEYS
    assert (c["name"], c["pan"], c["pincode"], c["registration_type"]) == (
        "Sunrise", "AAAAA0000A", "560001", "Composition")
    r = _patch(client, {"gstin": GSTIN_KA.lower()})
    assert r.status_code == 200, r.text
    assert r.json()["company"]["gstin"] == GSTIN_KA
    assert r.json()["company"]["state_code"] == "29"
    # persisted
    assert client.get("/api/v1/company").json()["company"]["state_code"] == "29"


def test_patch_422_rules(client):
    _org_company(client, gstin=GSTIN_MH)
    for body in ({"name": "  "}, {"name": "x" * 201},
                 {"gstin": "27AAAAA0000A1Z5"},           # bad checksum
                 {"gstin": GSTIN_KA, "state_code": "27"},  # conflicts
                 {"registration_type": "SEZ"}, {"pincode": "5600"},
                 {"pan": "123"}, {"state_code": "99"},
                 {"fy_start": "2026-04-01"}, {"stock_enabled": "no"},
                 {"stock_enabled": None}, {"stock_enabled": 0},
                 {"bogus": 1}, {"name": 5}):
        r = _patch(client, body)
        assert r.status_code == 422, (body, r.text)
        assert isinstance(r.json()["detail"], str)
    # blank values are allowed for the optional fields
    assert _patch(client, {"gstin": "", "pan": "", "pincode": ""}
                  ).status_code == 200


def test_patch_409_duplicate_gstin_and_state_after_posting(client):
    org_id, _a = _org_company(client, gstin=GSTIN_MH)
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_KA})     # active → B
    r = _patch(client, {"gstin": GSTIN_MH})
    assert r.status_code == 409, r.text
    fy = _create_fy(client)
    _post_one_voucher(client, fy)
    r = _patch(client, {"state_code": "27", "gstin": ""})
    assert r.status_code == 409, r.text
    assert "state" in r.json()["detail"]
    # other edits still allowed after posting
    assert _patch(client, {"address": "Indiranagar"}).status_code == 200


def test_patch_audit_and_permissions(client):
    org_id, company_id = _org_company(client, gstin=GSTIN_MH)
    assert _patch(client, {"address": "A1"}).status_code == 200
    assert _patch(client, {"address": "A1"}).status_code == 200   # no-op
    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        rows = repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id), entity_type="company")
    assert [r.action for r in rows] == ["company.update", "company.create"]
    rows = rows[:-1]
    assert rows[0].before_json["address"] == ""
    assert rows[0].after_json["address"] == "A1"

    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "acc@x.com",
                      "grants": [{"company_id": company_id,
                                  "role": "finance_manager"}]})
    other = _new_client(client)
    _signin(other, "acc", "acc@x.com")
    assert other.get("/api/v1/company").status_code == 200
    assert _patch(other, {"address": "B"}).status_code == 403


def test_patch_stock_enabled_toggle(client):
    """Plan 0013 D1: K2 switches stock off/on; audited; stock routes follow."""
    org_id, company_id = _org_company(client, gstin=GSTIN_MH)
    assert client.get("/api/v1/company").json()["company"]["stock_enabled"]
    r = _patch(client, {"stock_enabled": False})
    assert r.status_code == 200, r.text
    assert r.json()["company"]["stock_enabled"] is False
    assert client.get("/api/v1/company").json()["company"][
        "stock_enabled"] is False
    r = client.post("/api/v1/stock-items",
                    json={"name": "Widget", "gst_rate": "18", "unit": "NOS"})
    assert r.status_code == 409, r.text
    r = _patch(client, {"stock_enabled": "no"})
    assert r.status_code == 422
    assert r.json()["detail"] == "stock_enabled must be true or false"
    assert _patch(client, {"stock_enabled": True}).status_code == 200
    assert client.get("/api/v1/company").json()["company"]["stock_enabled"]

    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        rows = repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id), entity_type="company")
    flips = [(r.before_json["stock_enabled"], r.after_json["stock_enabled"])
             for r in rows if r.action == "company.update"]
    assert sorted(flips) == [(False, True), (True, False)]


def test_patch_gst_filing_frequency(client):
    """Plan 0018 C1 (C-C1): monthly by default; PATCH sets quarterly/monthly;
    any other value is a 422; audited as company.update; org:manage only."""
    org_id, company_id = _org_company(client, gstin=GSTIN_MH)
    assert client.get("/api/v1/company").json()["company"][
        "gst_filing_frequency"] == "monthly"
    r = _patch(client, {"gst_filing_frequency": "quarterly"})
    assert r.status_code == 200, r.text
    assert r.json()["company"]["gst_filing_frequency"] == "quarterly"
    assert client.get("/api/v1/company").json()["company"][
        "gst_filing_frequency"] == "quarterly"
    for bad in ("yearly", "", None, 3):
        r = _patch(client, {"gst_filing_frequency": bad})
        assert r.status_code == 422, bad
        assert r.json()["detail"] == (
            "gst_filing_frequency must be one of monthly, quarterly")
    assert _patch(client, {"gst_filing_frequency": "monthly"}).status_code == 200

    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        rows = repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id), entity_type="company")
    assert [r.action for r in rows] == (["company.update"] * 2
                                        + ["company.create"])
    rows = rows[:-1]
    first = rows[-1]                     # newest first
    assert first.before_json["gst_filing_frequency"] == "monthly"
    assert first.after_json["gst_filing_frequency"] == "quarterly"

    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "acc@x.com",
                      "grants": [{"company_id": company_id,
                                  "role": "finance_manager"}]})
    other = _new_client(client)
    _signin(other, "acc", "acc@x.com")
    assert _patch(other, {"gst_filing_frequency": "quarterly"}
                  ).status_code == 403
