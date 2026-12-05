"""Plan 0015 B1 — account-group writes (G1–G4)."""
from __future__ import annotations

import uuid

import pytest

from test_accounting_api import GSTIN_B, _new_client, _signin
from test_fy_routes import _audit_rows
from test_ledger_balances import _journal, _make_ledger
from test_opening_balances import _books

BUILT_IN = "Built-in groups can't be renamed, moved or deleted"
NOT_EMPTY = "Move or delete its ledgers and sub-groups first"


def _rows(client):
    return {g["name"]: g for g in
            client.get("/api/v1/account-groups").json()["account_groups"]}


def _env(client):
    org, co, fy, ids = _books(client)
    return {"org": org, "company": co, "fy": fy, "ids": ids,
            "g": {n: r["id"] for n, r in _rows(client).items()}}


def _create(client, name, parent_id):
    return client.post("/api/v1/masters/account-groups",
                       json={"name": name, "parent_id": parent_id})


def _made(client, name, parent_id):
    r = _create(client, name, parent_id)
    assert r.status_code == 201, r.text
    return r.json()["account_group"]


def _patch(client, gid, body):
    return client.patch(f"/api/v1/masters/account-groups/{gid}", json=body)


def _delete(client, gid):
    return client.delete(f"/api/v1/masters/account-groups/{gid}")


def _refused(r, code, detail):
    assert (r.status_code, r.json()["detail"]) == (code, detail)


def test_create_takes_the_parents_nature_and_is_audited(client, engine):
    env = _env(client)
    row = _made(client, "  Office Costs ", env["g"]["Indirect Expenses"])
    assert row == {
        "id": row["id"], "parent_id": env["g"]["Indirect Expenses"],
        "name": "Office Costs", "nature": "expense", "is_system": False,
        "ledger_count": 0, "child_count": 0, "used": False,
        "locked_children": False}
    assert _rows(client)["Indirect Expenses"]["child_count"] == 1
    [audit] = _audit_rows(engine, env, "account_group.create")
    assert audit.entity_id == uuid.UUID(row["id"])
    assert audit.after_json == {"name": "Office Costs", "nature": "expense",
                                "parent_id": env["g"]["Indirect Expenses"]}


@pytest.mark.parametrize("extra", [{}, {"parent_id": None}, {"parent_id": ""}])
def test_no_new_top_level_groups(client, extra):
    _env(client)
    r = client.post("/api/v1/masters/account-groups",
                    json={"name": "Top", **extra})
    _refused(r, 422, "Choose a parent group; top-level groups are built in")


@pytest.mark.parametrize("parent", ["Cash-in-Hand", "Bank Accounts",
                                    "Stock-in-Hand", "Sundry Debtors",
                                    "Sundry Creditors"])
def test_locked_parents(client, parent):
    env = _env(client)
    assert _rows(client)[parent]["locked_children"] is True
    _refused(_create(client, "Sub", env["g"][parent]), 422,
             f"{parent} can't have sub-groups")


@pytest.mark.parametrize("over", [
    {"nature": "income"}, {"name": "  "}, {"name": "x" * 129},
    {"parent_id": "nope"}, {"name": 5}])
def test_create_422(client, over):
    env = _env(client)
    body = {"name": "Sub", "parent_id": env["g"]["Indirect Expenses"], **over}
    r = client.post("/api/v1/masters/account-groups", json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_names_are_unique_in_any_case(client):
    env = _env(client)
    parent = env["g"]["Indirect Expenses"]
    _refused(_create(client, "bank ACCOUNTS", parent), 409,
             "A group named 'Bank Accounts' already exists")
    first = _made(client, "Travel", parent)
    _made(client, "Meals", parent)
    _refused(_patch(client, first["id"], {"name": "meals"}), 409,
             "A group named 'Meals' already exists")
    assert _patch(client, first["id"], {"name": "TRAVEL"}).status_code == 200


def test_built_ins_are_fixed(client):
    env = _env(client)
    gid = env["g"]["Indirect Expenses"]
    _refused(_patch(client, gid, {"name": "Other"}), 409, BUILT_IN)
    _refused(_patch(client, gid, {"parent_id": env["g"]["Current Assets"]}),
             409, BUILT_IN)
    _refused(_delete(client, gid), 409, BUILT_IN)


def test_move_re_natures_the_subtree_while_unused(client, engine):
    env = _env(client)
    top = _made(client, "Top", env["g"]["Indirect Expenses"])
    child = _made(client, "Child", top["id"])
    grandchild = _made(client, "Grandchild", child["id"])
    _make_ledger(engine, env["org"], env["company"], "Idle", "Grandchild")

    for target in (top["id"], grandchild["id"]):
        _refused(_patch(client, top["id"], {"parent_id": target}), 422,
                 "A group can't move under itself")
    _refused(_patch(client, top["id"],
                    {"parent_id": env["g"]["Bank Accounts"]}),
             422, "Bank Accounts can't have sub-groups")
    _refused(_patch(client, top["id"], {"parent_id": None}), 422,
             "Choose a parent group; top-level groups are built in")

    r = _patch(client, top["id"], {"parent_id": env["g"]["Current Assets"]})
    assert r.status_code == 200, r.text
    assert r.json()["account_group"]["nature"] == "asset"
    rows = _rows(client)
    assert {rows[n]["nature"] for n in ("Top", "Child", "Grandchild")} == {
        "asset"}
    assert rows["Grandchild"]["ledger_count"] == 1
    [audit] = _audit_rows(engine, env, "account_group.update")
    assert (audit.before_json["nature"], audit.after_json["nature"]) == (
        "expense", "asset")
    assert audit.after_json["parent_id"] == env["g"]["Current Assets"]


def test_a_used_group_can_be_renamed_but_not_moved(client, engine):
    env = _env(client)
    top = _made(client, "Top", env["g"]["Indirect Expenses"])
    child = _made(client, "Child", top["id"])
    led = _make_ledger(engine, env["org"], env["company"], "Couriers", "Child")
    _journal(client, env["fy"], "2026-04-10", led, env["ids"]["retained"], "500.00")

    rows = _rows(client)
    assert [rows[n]["used"] for n in ("Child", "Top", "Indirect Expenses")] == [
        True, True, True]
    assert rows["Bank Accounts"]["used"] is False
    for g in (top, child):
        _refused(_patch(client, g["id"],
                        {"parent_id": env["g"]["Current Assets"]}),
                 409, f"{g['name']} has posted entries under it; it can't be moved")
    r = _patch(client, top["id"],
               {"name": "Overheads",
                "parent_id": env["g"]["Indirect Expenses"]})      # unchanged
    assert r.status_code == 200 and r.json()["account_group"]["name"] == (
        "Overheads")


def test_delete_only_an_empty_user_group(client, engine):
    env = _env(client)
    top = _made(client, "Top", env["g"]["Indirect Expenses"])
    child = _made(client, "Child", top["id"])
    _refused(_delete(client, top["id"]), 409, NOT_EMPTY)           # sub-group
    led = _make_ledger(engine, env["org"], env["company"], "Idle", "Child")
    _refused(_delete(client, child["id"]), 409, NOT_EMPTY)         # ledger
    assert client.delete(f"/api/v1/masters/ledgers/{led}").status_code == 204
    for g in (child, top):
        assert _delete(client, g["id"]).status_code == 204
    assert not {"Top", "Child"} & set(_rows(client))
    assert len(_audit_rows(engine, env, "account_group.delete")) == 2
    assert _delete(client, top["id"]).status_code == 404
    assert _delete(client, "nope").status_code == 404


def _statements(client, env):
    out = {}
    for path, key, params in (
            ("profit-and-loss", "profit_and_loss", {"to": "2027-03-31"}),
            ("balance-sheet", "balance_sheet", {"as_of": "2027-03-31"})):
        r = client.get(f"/api/v1/reports/{path}",
                       params={"fy_id": env["fy"], **params})
        assert r.status_code == 200, r.text
        out[key] = r.json()[key]
    return out


def test_reports_are_unchanged_by_a_user_sub_group(client, engine):
    env = _env(client)
    sub = _made(client, "Office Costs", env["g"]["Indirect Expenses"])
    led = _make_ledger(engine, env["org"], env["company"], "Couriers",
                       "Indirect Expenses")
    _journal(client, env["fy"], "2026-04-10", led, env["ids"]["retained"], "500.00")
    direct = _statements(client, env)

    # the same ledger, now under the sub-group (M4 refuses to move a used
    # ledger, so move it in the database)
    from app.adapters.persistence import repositories as repo
    from test_ledger_balances import _session
    with _session(engine, env["org"], env["company"]) as s:
        repo.SqlLedgerRepo(s).update(uuid.UUID(led),
                                     account_group_id=uuid.UUID(sub["id"]))
    nested = _statements(client, env)

    pnl, pnl2 = direct["profit_and_loss"], nested["profit_and_loss"]
    for key in ("gross_profit", "net_profit"):
        assert pnl[key] == pnl2[key]
    bs, bs2 = direct["balance_sheet"], nested["balance_sheet"]
    for key in ("current_profit", "equity_and_liabilities_total", "balanced",
                "difference"):
        assert bs[key] == bs2[key]
    assert bs["assets"]["total"] == bs2["assets"]["total"]
    assert bs2["balanced"] is True
    assert pnl2["indirect_expenses"]["total"] == "500.00"
    assert pnl["indirect_expenses"]["total"] == "500.00"


def test_another_companys_group_is_404(client):
    env = _env(client)
    mine = _made(client, "Mine", env["g"]["Indirect Expenses"])
    client.post(f"/api/v1/orgs/{env['org']}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    assert _create(client, "Sub", mine["id"]).status_code == 404
    assert _patch(client, mine["id"], {"name": "x"}).status_code == 404
    assert _delete(client, mine["id"]).status_code == 404


@pytest.mark.parametrize("role,code", [("data_entry_operator", 403),
                                       ("auditor", 403), ("accountant", 201)])
def test_write_permission(client, role, code):
    env = _env(client)
    client.post(f"/api/v1/orgs/{env['org']}/invitations",
                json={"email": "w@x.com",
                      "grants": [{"company_id": env["company"], "role": role}]})
    w = _new_client(client)
    _signin(w, "w", "w@x.com")
    parent = env["g"]["Indirect Expenses"]
    assert _create(w, "Sub", parent).status_code == code
    if code == 403:
        assert _patch(w, parent, {"name": "x"}).status_code == 403
        assert _delete(w, parent).status_code == 403
