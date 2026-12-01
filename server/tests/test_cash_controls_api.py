"""Plan 0010 BE8 — K9 preview ``balance_checks`` + K10 no-negative-cash post."""
from __future__ import annotations

from test_entries_api import _books, _payment, _receipt

K9_KEYS = {"ledger_id", "ledger_name", "kind", "balance_before",
           "balance_after", "lowest_after", "lowest_on", "status", "message"}


def _opening(client, fy, ids, cash="1500.00"):
    by_code = {x["code"]: x["id"] for x in
               client.get("/api/v1/ledgers").json()["ledgers"] if x["code"]}
    r = client.put(f"/api/v1/financial-years/{fy}/opening-balances", json={
        "lines": [{"ledger_id": ids["cash"], "debit": cash},
                  {"ledger_id": by_code["RETAINED_EARNINGS"], "credit": cash}]})
    assert r.status_code == 200, r.text


def _preview(client, body):
    r = client.post("/api/v1/entries/preview", json=body)
    assert r.status_code == 200, r.text
    return r.json()["preview"]


def _save_and_post(client, body):
    v = client.post("/api/v1/entries", json=body).json()["voucher"]
    return v["id"], client.post(f"/api/v1/vouchers/{v['id']}/post")


def test_cash_payment_beyond_balance_blocks_and_post_409(client):
    _o, _c, fy, ids = _books(client)
    _opening(client, fy, ids, "1500.00")
    body = {**_payment(fy, ids), "amount": "2500.00", "date": "2026-12-01"}
    [chk] = _preview(client, body)["balance_checks"]
    assert set(chk) == K9_KEYS
    assert chk == {"ledger_id": ids["cash"], "ledger_name": "Cash",
                   "kind": "cash", "balance_before": "1500.00",
                   "balance_after": "-1000.00", "lowest_after": "-1000.00",
                   "lowest_on": "2026-12-01", "status": "block",
                   "message": "Cash would go ₹1,000.00 below zero on "
                              "1-Dec-2026. Record the cash coming in first."}
    vid, r = _save_and_post(client, body)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == chk["message"]
    assert client.get(f"/api/v1/vouchers/{vid}").json()["voucher"][
        "status"] == "draft"
    # within the balance → ok and posts
    ok = {**body, "amount": "1500.00"}
    [chk] = _preview(client, ok)["balance_checks"]
    assert chk["status"] == "ok" and chk["balance_after"] == "0.00"
    assert _save_and_post(client, ok)[1].status_code == 200


def test_back_dated_cash_payment_refused_when_a_later_day_dips(client):
    _o, _c, fy, ids = _books(client)
    _opening(client, fy, ids, "5000.00")
    assert _save_and_post(client, {**_payment(fy, ids), "amount": "4000.00",
                                   "date": "2026-06-10"})[1].status_code == 200
    back = {**_payment(fy, ids), "amount": "2000.00", "date": "2026-05-01"}
    [chk] = _preview(client, back)["balance_checks"]
    assert (chk["balance_after"], chk["lowest_after"], chk["lowest_on"],
            chk["status"]) == ("3000.00", "-1000.00", "2026-06-10", "block")
    assert _save_and_post(client, back)[1].status_code == 409


def test_bank_overdraft_warns_and_posts(client):
    _o, _c, fy, ids = _books(client)
    body = {**_payment(fy, ids), "cash_bank_ledger_id": ids["bank"],
            "amount": "25000.00"}
    [chk] = _preview(client, body)["balance_checks"]
    assert chk["kind"] == "bank" and chk["status"] == "warn"
    assert _save_and_post(client, body)[1].status_code == 200


def test_receipt_is_ok_and_cancel_of_it_still_succeeds(client):
    _o, _c, fy, ids = _books(client)
    rec = {**_receipt(fy, ids), "cash_bank_ledger_id": ids["cash"],
           "amount": "3000.00", "date": "2026-05-10"}
    [chk] = _preview(client, rec)["balance_checks"]
    assert chk["status"] == "ok" and chk["balance_after"] == "3000.00"
    rid, r = _save_and_post(client, rec)
    assert r.status_code == 200
    assert _save_and_post(client, {**_payment(fy, ids), "amount": "3000.00",
                                   "date": "2026-05-11"})[1].status_code == 200
    # cancelling the receipt drives cash to -3000 — corrections are never blocked
    r = client.post(f"/api/v1/vouchers/{rid}/cancel", json={"reason": "dup"})
    assert r.status_code == 200, r.text


def test_preview_without_cash_or_bank_has_empty_checks(client):
    from test_entries_api import _sales
    _o, _c, fy, ids = _books(client)
    assert _preview(client, _sales(fy, ids))["balance_checks"] == []
