"""Phase C4.4 — the tenant-scoped /api/v1 accounting engine surface.

End-to-end over the API (test Postgres + fakeredis + fake IdP): create a FY
(seeds masters), capture a draft, post it, read the trial balance, then cancel /
reverse — all behind authz + RLS. Also: maker-checker enforcement (an accountant
may write a draft but not post), cross-company isolation, and auth required.
"""
from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.domain import coa
from app.ports.identity_provider import ExternalIdentity

GSTIN_A = "27AAAAA0000A1Z5"
GSTIN_B = "29BBBBB0000B1Z5"


def _new_client(primary):
    c = TestClient(primary.app, follow_redirects=False)
    c.idp, c.emails, c.app = primary.idp, primary.emails, primary.app
    return c


def _signin(client, sub, email):
    client.idp.identity = ExternalIdentity(google_sub=sub, email=email,
                                           name="U", email_verified=True)
    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback", params={"code": "c", "state": "test-state"})


def _org_company(client, gstin=GSTIN_A):
    _signin(client, "admin", "admin@x.com")
    org_id = client.post("/api/v1/orgs", json={"name": "Firm"}).json()["org"]["id"]
    company_id = client.post(f"/api/v1/orgs/{org_id}/companies",
                             json={"name": "Co A", "gstin": gstin}
                             ).json()["company"]["id"]
    return org_id, company_id


def _create_fy(client):
    """The active company's FY 2026-27. Since plan 0010 K3 a company is created
    with its first FY (the test clock pins it to 2026-27), so return that one;
    POST only for a company that has none."""
    for f in client.get("/api/v1/financial-years").json()["financial_years"]:
        if f["start_date"] == "2026-04-01":
            return f["id"]
    r = client.post("/api/v1/financial-years",
                    json={"start_date": "2026-04-01", "end_date": "2027-03-31",
                          "label": "2026-27"})
    assert r.status_code == 201, r.text
    return r.json()["financial_year"]["id"]


def _ledgers_by_code(client):
    rows = client.get("/api/v1/ledgers").json()["ledgers"]
    return {x["code"]: x["id"] for x in rows if x["code"]}


def _journal_type(client):
    types = client.get("/api/v1/voucher-types").json()["voucher_types"]
    return next(t["id"] for t in types if t["code"] == "JOURNAL")


def _balanced_draft_body(fy_id, jrnl_id, led, amount="1000.00"):
    return {"fy_id": fy_id, "voucher_type_id": jrnl_id, "date": "2026-04-10",
            "lines": [
                {"ledger_id": led[coa.CODE_SUNDRY_DEBTORS], "debit": amount},
                {"ledger_id": led[coa.CODE_OUTPUT_CGST], "credit": amount}]}


# --- C4.4 happy path: create FY → draft → post → trial balance ---------------
def test_full_lifecycle(client):
    _org_company(client)
    fy_id = _create_fy(client)
    led = _ledgers_by_code(client)
    jrnl = _journal_type(client)
    assert coa.CODE_SUNDRY_DEBTORS in led          # masters were seeded by FY create

    # create a draft — no ledger impact yet
    r = client.post("/api/v1/vouchers", json=_balanced_draft_body(fy_id, jrnl, led))
    assert r.status_code == 201, r.text
    vid = r.json()["voucher"]["id"]
    assert r.json()["voucher"]["status"] == "draft"
    assert r.json()["voucher"]["number"] is None

    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy_id}).json()
    assert tb["trial_balance"]["lines"] == []      # draft is invisible

    # post it
    r = client.post(f"/api/v1/vouchers/{vid}/post")
    assert r.status_code == 200, r.text
    assert r.json()["voucher"]["status"] == "posted"
    assert r.json()["voucher"]["number"] == "J0001"

    # trial balance now balances, Debtors carries 1000 Dr
    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy_id}).json()["trial_balance"]
    assert tb["balanced"] is True
    assert tb["total_debit"] == "1000.00" and tb["total_credit"] == "1000.00"
    debtors = next(ln for ln in tb["lines"] if ln["code"] == coa.CODE_SUNDRY_DEBTORS)
    assert debtors["debit"] == "1000.00"

    # ledger view drill-down
    lv = client.get(f"/api/v1/ledgers/{led[coa.CODE_SUNDRY_DEBTORS]}/entries",
                    params={"fy_id": fy_id}).json()["ledger"]
    assert lv["net"] == "1000.00" and len(lv["entries"]) == 1


def test_cancel_and_reverse_over_api(client):
    _org_company(client)
    fy_id = _create_fy(client)
    led = _ledgers_by_code(client)
    jrnl = _journal_type(client)

    vid = client.post("/api/v1/vouchers",
                      json=_balanced_draft_body(fy_id, jrnl, led)).json()["voucher"]["id"]
    client.post(f"/api/v1/vouchers/{vid}/post")

    # cancel requires a reason (missing → 422 from the schema)
    assert client.post(f"/api/v1/vouchers/{vid}/cancel", json={}).status_code == 422

    r = client.post(f"/api/v1/vouchers/{vid}/cancel",
                    json={"reason": "entered in error"})
    assert r.status_code == 200, r.text
    assert r.json()["voucher"]["status"] == "cancelled"
    assert r.json()["voucher"]["cancelled_by_voucher_id"] is not None

    # a fresh posted voucher can be reversed
    vid2 = client.post("/api/v1/vouchers",
                       json=_balanced_draft_body(fy_id, jrnl, led)).json()["voucher"]["id"]
    client.post(f"/api/v1/vouchers/{vid2}/post")
    r = client.post(f"/api/v1/vouchers/{vid2}/reverse",
                    json={"reversal_date": "2026-05-02", "reason": "reversed"})
    assert r.status_code == 200, r.text
    assert r.json()["voucher"]["reverses_voucher_id"] == vid2


def test_post_into_locked_month_is_refused(client):
    org_id, company_id = _org_company(client)
    fy_id = _create_fy(client)
    led = _ledgers_by_code(client)
    jrnl = _journal_type(client)
    vid = client.post("/api/v1/vouchers",
                      json=_balanced_draft_body(fy_id, jrnl, led)).json()["voucher"]["id"]

    # lock April (month 1) then posting into it is refused (409)
    assert client.post(f"/api/v1/financial-years/{fy_id}/periods/1/lock",
                       json={"reason": "month-end"}).status_code == 200
    refused = client.post(f"/api/v1/vouchers/{vid}/post")
    assert refused.status_code == 409
    # plain wording, shown to the user as is (D-008)
    assert refused.json()["detail"] == (
        "April 2026 (FY 2026-27) is locked. Ask an admin to unlock it in "
        "Settings → Financial years, then post again.")

    # unlock → posting allowed again
    assert client.post(f"/api/v1/financial-years/{fy_id}/periods/1/unlock",
                       json={}).status_code == 200
    assert client.post(f"/api/v1/vouchers/{vid}/post").status_code == 200


# --- authz: maker-checker at the route --------------------------------------
def test_accountant_may_draft_but_not_post(client):
    org_id, company_id = _org_company(client)
    fy_id = _create_fy(client)
    led = _ledgers_by_code(client)
    jrnl = _journal_type(client)

    # invite an accountant (a maker) to the company
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "maker@x.com",
                      "grants": [{"company_id": company_id, "role": "accountant"}]})

    worker = _new_client(client)
    _signin(worker, "maker", "maker@x.com")        # invite auto-accepts, active co = A

    # maker CAN create a draft (vouchers:write)
    r = worker.post("/api/v1/vouchers", json=_balanced_draft_body(fy_id, jrnl, led))
    assert r.status_code == 201, r.text
    vid = r.json()["voucher"]["id"]
    # but CANNOT post it (vouchers:post is checker-only) → 403
    assert worker.post(f"/api/v1/vouchers/{vid}/post").status_code == 403


# --- RLS: cross-company isolation + auth required ---------------------------
def test_cross_company_isolation_and_auth(client):
    org_id, company_a = _org_company(client)
    fy_id = _create_fy(client)
    led = _ledgers_by_code(client)
    jrnl = _journal_type(client)
    vid = client.post("/api/v1/vouchers",
                      json=_balanced_draft_body(fy_id, jrnl, led)).json()["voucher"]["id"]

    # second company under the same org; switch active to it
    company_b = client.post(f"/api/v1/orgs/{org_id}/companies",
                            json={"name": "Co B", "gstin": GSTIN_B}
                            ).json()["company"]["id"]
    # (active company is now B)
    assert client.get("/api/v1/vouchers").json()["vouchers"] == []
    assert client.get(f"/api/v1/vouchers/{vid}").status_code == 404

    # no session → 401
    anon = TestClient(client.app, follow_redirects=False)
    assert anon.get("/api/v1/vouchers").status_code == 401


def test_create_draft_rejects_another_companys_references(client):
    """A draft POSTed with another company's financial-year, voucher-type or
    ledger id is refused at save time (404). Postgres FK checks bypass RLS, so
    this gap used to be caught only at POST; it is now closed at the draft tier
    (``vouchers.CrossCompanyReference``)."""
    org_id, company_a = _org_company(client)
    fy_a = _create_fy(client)
    led_a = _ledgers_by_code(client)
    jrnl_a = _journal_type(client)
    body_a = _balanced_draft_body(fy_a, jrnl_a, led_a)

    # second company under the same org; active company becomes B
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    fy_b = _create_fy(client)
    led_b = _ledgers_by_code(client)
    jrnl_b = _journal_type(client)

    # whole body is A's → every reference is foreign
    assert client.post("/api/v1/vouchers", json=body_a).status_code == 404

    # B's own header, but one line names A's ledger → still refused
    mixed = _balanced_draft_body(fy_b, jrnl_b, led_b)
    mixed["lines"][0]["ledger_id"] = led_a[coa.CODE_SUNDRY_DEBTORS]
    assert client.post("/api/v1/vouchers", json=mixed).status_code == 404

    # B's own references still create a draft
    ok = client.post("/api/v1/vouchers",
                     json=_balanced_draft_body(fy_b, jrnl_b, led_b))
    assert ok.status_code == 201, ok.text

    # exactly the one valid draft exists for B
    assert len(client.get("/api/v1/vouchers").json()["vouchers"]) == 1


def test_list_financial_years_is_company_scoped(client):
    org_id, company_a = _org_company(client)
    fy_a = _create_fy(client)

    r = client.get("/api/v1/financial-years")
    assert r.status_code == 200, r.text
    fys = r.json()["financial_years"]
    assert [f["id"] for f in fys] == [fy_a]
    assert fys[0]["label"] == "FY 2026-27"      # created with the company (K3)

    # a second company (active becomes B) sees its own years, never A's
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    fys_b = client.get("/api/v1/financial-years").json()["financial_years"]
    assert len(fys_b) == 1 and fys_b[0]["id"] != fy_a
