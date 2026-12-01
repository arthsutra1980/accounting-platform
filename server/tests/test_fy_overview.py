"""Plan 0010 BE6 — FY list extras (K4) + GET /financial-years/{id}/periods (K6)."""
from __future__ import annotations

import uuid

from test_accounting_api import (_balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code,
                                 _org_company)

K4_FY_KEYS = {"id", "start_date", "end_date", "label", "status", "is_earliest",
              "opening"}
K6_PERIOD_KEYS = {"id", "fy_id", "month", "status", "locked_by", "locked_at",
                  "start_date", "end_date", "label"}
LABELS = ["Apr 2026", "May 2026", "Jun 2026", "Jul 2026", "Aug 2026",
          "Sep 2026", "Oct 2026", "Nov 2026", "Dec 2026", "Jan 2027",
          "Feb 2027", "Mar 2027"]


def _fys(client):
    return client.get("/api/v1/financial-years").json()["financial_years"]


def test_fy_list_is_earliest_and_opening(client):
    _org_company(client)
    first = _create_fy(client)
    r = client.post("/api/v1/financial-years", json={
        "start_date": "2027-04-01", "end_date": "2028-03-31",
        "label": "FY 2027-28"})
    second = r.json()["financial_year"]["id"]
    rows = {f["id"]: f for f in _fys(client)}
    for f in rows.values():
        assert set(f) == K4_FY_KEYS
        assert f["opening"] == {"status": "none", "voucher_id": None}
    assert rows[first]["is_earliest"] is True
    assert rows[second]["is_earliest"] is False

    # post something in FY1, close into FY2 → FY2 has a live opening voucher
    v = client.post("/api/v1/vouchers", json=_balanced_draft_body(
        first, _journal_type(client), _ledgers_by_code(client))).json()["voucher"]
    assert client.post(f"/api/v1/vouchers/{v['id']}/post").status_code == 200
    assert client.post(f"/api/v1/financial-years/{first}/close",
                       json={"new_fy_id": second}).status_code == 200
    rows = {f["id"]: f for f in _fys(client)}
    assert rows[second]["opening"]["status"] == "posted"
    assert uuid.UUID(rows[second]["opening"]["voucher_id"])
    assert rows[first]["opening"]["status"] == "none"


def test_periods_shape_order_and_labels(client):
    _org_company(client)
    fy = _create_fy(client)
    client.post(f"/api/v1/financial-years/{fy}/periods/9/lock", json={})
    r = client.get(f"/api/v1/financial-years/{fy}/periods")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"periods"}
    rows = r.json()["periods"]
    assert [p["month"] for p in rows] == list(range(1, 13))
    assert [p["label"] for p in rows] == LABELS
    for p in rows:
        assert set(p) == K6_PERIOD_KEYS and p["fy_id"] == fy
    assert (rows[0]["start_date"], rows[0]["end_date"]) == ("2026-04-01",
                                                            "2026-04-30")
    assert (rows[10]["start_date"], rows[10]["end_date"]) == ("2027-02-01",
                                                              "2027-02-28")
    assert rows[8]["status"] == "locked" and rows[8]["locked_by"]
    assert rows[0]["status"] == "open" and rows[0]["locked_at"] is None


def test_periods_unknown_fy_is_404(client):
    _org_company(client)
    r = client.get(f"/api/v1/financial-years/{uuid.uuid4()}/periods")
    assert r.status_code == 404
