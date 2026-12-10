"""Plan 0009 BE6 — POST /entries/preview (C4) + POST /entries (C5) over the API.

Company A is in Maharashtra (state 27). The customer is in Karnataka (29 →
inter / IGST under ``auto``); the supplier is in Maharashtra (27 → intra).
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from test_accounting_api import (GSTIN_B, _create_fy, _new_client,
                                 _org_company, _signin)

PREVIEW_KEYS = {"type", "voucher_type_id", "voucher_type_name", "date", "lines",
                "total_debit", "total_credit", "balanced", "tax", "note",
                "balance_checks",                     # + K9 (plan 0010)
                "items", "stock_checks",              # + S5 (plan 0012)
                "gst", "gst_warnings"}                # + A-C1 (plan 0018)
LINE_KEYS = {"ledger_id", "ledger_name", "role", "debit", "credit",
             "will_create"}
TAX_KEYS = {"split", "cgst", "sgst", "igst", "round_off", "invoice_total",
            "reverse_charge", "cess"}    # plan 0018 E-C3


def _ledger(client, body):
    r = client.post("/api/v1/ledgers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["ledger"]["id"]


def _books(client):
    org_id, company_id = _org_company(client)
    fy = _create_fy(client)
    ids = {
        "customer": _ledger(client, {"kind": "customer", "name": "Acme Traders",
                                     "state_code": "29"}),
        "supplier": _ledger(client, {"kind": "supplier", "name": "Steel Co",
                                     "state_code": "27"}),
        "bank": _ledger(client, {"kind": "bank", "name": "HDFC Current A/c"}),
        "rent": _ledger(client, {"kind": "expense", "name": "Rent"}),
    }
    ledgers = client.get("/api/v1/ledgers").json()["ledgers"]
    ids["cash"] = next(x["id"] for x in ledgers if x["code"] == "CASH")
    return org_id, company_id, fy, ids


def _open_cash(client, fy, ids, amount):
    """Opening balance Cash Dr ``amount`` / Retained Earnings Cr (plan 0010 K8)
    — a cash payment posts only if the cash is there (K10)."""
    retained = next(x["id"] for x in client.get("/api/v1/ledgers").json()[
        "ledgers"] if x["code"] == "RETAINED_EARNINGS")
    r = client.put(f"/api/v1/financial-years/{fy}/opening-balances", json={
        "lines": [{"ledger_id": ids["cash"], "debit": amount},
                  {"ledger_id": retained, "credit": amount}]})
    assert r.status_code == 200, r.text


def _sales(fy, ids, **kw):
    body = {"type": "sales", "fy_id": fy, "date": "2026-04-30",
            "party_ledger_id": ids["customer"], "taxable_value": "10000.00",
            "gst_rate": "18", "place_of_supply": "auto"}
    body.update(kw)
    return body


def _purchase(fy, ids):
    return {"type": "purchase", "fy_id": fy, "date": "2026-05-02",
            "party_ledger_id": ids["supplier"], "taxable_value": "999.99",
            "gst_rate": "18", "place_of_supply": "auto",
            "narration": "steel rods"}


def _receipt(fy, ids):
    return {"type": "receipt", "fy_id": fy, "date": "2026-05-10",
            "party_ledger_id": ids["customer"], "amount": "5000.00",
            "cash_bank_ledger_id": ids["bank"]}


def _payment(fy, ids):
    return {"type": "payment", "fy_id": fy, "date": "2026-05-11",
            "pay_to": "expense", "expense_ledger_id": ids["rent"],
            "amount": "1200.00", "cash_bank_ledger_id": ids["cash"]}


def _row_counts(company_id, org_id):
    from app import deps
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        return {t: s.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                for t in ("ledgers", "parties", "vouchers", "voucher_lines",
                          "audit_logs")}


def test_preview_shapes_each_type_and_writes_nothing(client):
    org_id, company_id, fy, ids = _books(client)
    before = _row_counts(company_id, org_id)
    for body, vt in ((_sales(fy, ids), "Sales"), (_purchase(fy, ids), "Purchase"),
                     (_receipt(fy, ids), "Receipt"), (_payment(fy, ids), "Payment")):
        r = client.post("/api/v1/entries/preview", json=body)
        assert r.status_code == 200, r.text
        p = r.json()["preview"]
        assert set(r.json()) == {"preview"} and set(p) == PREVIEW_KEYS
        assert p["voucher_type_name"] == vt and p["balanced"] is True
        assert all(set(x) == LINE_KEYS for x in p["lines"])
        if body["type"] in ("sales", "purchase"):
            assert set(p["tax"]) == TAX_KEYS
        else:
            assert p["tax"] is None
    assert _row_counts(company_id, org_id) == before      # preview wrote 0 rows


def test_preview_sales_fixture_inter_igst(client):
    _o, _c, fy, ids = _books(client)
    p = client.post("/api/v1/entries/preview",
                    json=_sales(fy, ids)).json()["preview"]
    assert [(x["role"], x["ledger_name"], x["debit"], x["credit"],
             x["will_create"]) for x in p["lines"]] == [
        ("party", "Acme Traders", "11800.00", "0.00", False),
        ("nominal", "Sales GST 18%", "0.00", "10000.00", True),
        ("tax", "Output IGST", "0.00", "1800.00", False)]
    assert p["lines"][1]["ledger_id"] is None
    assert p["tax"]["split"] == "igst" and p["tax"]["invoice_total"] == "11800.00"


def test_entries_create_drafts_that_post_and_balance(client):
    org_id, company_id, fy, ids = _books(client)
    # Plan 0010 K10: the Payment below spends 1200 from Cash, so open with it.
    _open_cash(client, fy, ids, "1200.00")
    posted = []
    for body in (_sales(fy, ids), _purchase(fy, ids), _receipt(fy, ids),
                 _payment(fy, ids)):
        preview = client.post("/api/v1/entries/preview",
                              json=body).json()["preview"]
        r = client.post("/api/v1/entries", json=body)
        assert r.status_code == 201, r.text
        v = r.json()["voucher"]
        assert set(r.json()) == {"voucher"}
        assert v["status"] == "draft" and v["source"] == "manual"
        assert v["voucher_type_id"] == preview["voucher_type_id"]
        assert [(ln["debit"], ln["credit"]) for ln in v["lines"]] == \
            [(x["debit"], x["credit"]) for x in preview["lines"]]
        for ln, x in zip(v["lines"], preview["lines"]):
            if not x["will_create"]:
                assert ln["ledger_id"] == x["ledger_id"]
        pr = client.post(f"/api/v1/vouchers/{v['id']}/post")
        assert pr.status_code == 200, pr.text
        posted.append(pr.json()["voucher"])

    assert [v["narration"] for v in posted] == [
        "Sales – Acme Traders", "steel rods", "Receipt – Acme Traders",
        "Payment – Rent"]
    assert all(v["status"] == "posted" and v["number"] for v in posted)

    # the nominal now exists, and a second preview reuses it
    p = client.post("/api/v1/entries/preview",
                    json=_sales(fy, ids)).json()["preview"]
    assert p["lines"][1]["will_create"] is False and p["lines"][1]["ledger_id"]

    tb = client.get("/api/v1/trial-balance", params={"fy_id": fy}).json()
    tb = tb["trial_balance"]
    assert tb["balanced"] is True
    assert Decimal(tb["total_debit"]) == Decimal(tb["total_credit"]) > 0
    by_name = {x["name"]: x for x in tb["lines"]}
    assert by_name["Round Off"]["debit"] == "0.01"       # the 999.99 purchase
    assert by_name["Output IGST"]["credit"] == "1800.00"

    # one entry.create audit row per entry
    from app import deps
    from app.adapters.persistence import repositories as repo
    from app.adapters.persistence.db import set_rls_context
    with Session(deps.get_engine()) as s, s.begin():
        set_rls_context(s, uuid.UUID(org_id), uuid.UUID(company_id))
        rows = repo.SqlAuditLogRepo(s).list_for_company(
            uuid.UUID(company_id), entity_type="voucher")
    assert sum(1 for r in rows if r.action == "entry.create") == 4


def test_errors_422_and_404(client):
    org_id, _c, fy, ids = _books(client)
    # 422 with a string detail naming the field
    r = client.post("/api/v1/entries/preview",
                    json=_sales(fy, ids, gst_rate="7"))
    assert r.status_code == 422 and "gst_rate" in r.json()["detail"]
    r = client.post("/api/v1/entries",
                    json=_sales(fy, ids, party_ledger_id=ids["supplier"]))
    assert r.status_code == 422 and "party_ledger_id" in r.json()["detail"]
    r = client.post("/api/v1/entries/preview",
                    json=_sales(fy, ids, date="2027-04-01"))
    assert r.status_code == 422 and "date" in r.json()["detail"]
    r = client.post("/api/v1/entries/preview", json={"type": "sales"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    # unknown id in this company → 404
    r = client.post("/api/v1/entries/preview",
                    json=_sales(fy, ids, party_ledger_id=str(uuid.uuid4())))
    assert r.status_code == 404

    # another company's fy / ledger → 404
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})       # active → B
    fy_b = _create_fy(client)
    bank_b = _ledger(client, {"kind": "bank", "name": "B Bank"})
    assert client.post("/api/v1/entries/preview",
                       json=_sales(fy, ids)).status_code == 404     # A's fy
    foreign = _receipt(fy_b, ids)
    foreign["cash_bank_ledger_id"] = bank_b                  # B's, party A's
    assert client.post("/api/v1/entries", json=foreign).status_code == 404
    assert client.get("/api/v1/vouchers").json()["vouchers"] == []


def test_auditor_is_forbidden(client):
    org_id, company_id, fy, ids = _books(client)
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "aud@x.com",
                      "grants": [{"company_id": company_id, "role": "auditor"}]})
    aud = _new_client(client)
    _signin(aud, "aud", "aud@x.com")
    assert aud.post("/api/v1/entries/preview",
                    json=_sales(fy, ids)).status_code == 403
    assert aud.post("/api/v1/entries", json=_sales(fy, ids)).status_code == 403
