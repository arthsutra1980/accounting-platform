"""Plan 0015 B3 — stock groups (SG1–SG4) and ``group_id`` on stock items."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from test_accounting_api import GSTIN_B, _new_client, _signin
from test_stock_items_api import _audits, _books, _item

SG_KEYS = {"id", "parent_id", "name", "hsn_sac", "gst_rate", "item_count",
           "child_count",
    "cess_rate"}  # plan 0018 E3
NOT_EMPTY = "Move its items and sub-groups out first"
UNKNOWN_GROUP = "group_id must be a stock group of this company"


def _create(client, **body):
    return client.post("/api/v1/stock-groups", json=body)


def _group(client, name, **body):
    r = _create(client, name=name, **body)
    assert r.status_code == 201, r.text
    return r.json()["stock_group"]


def _patch(client, gid, body):
    return client.patch(f"/api/v1/stock-groups/{gid}", json=body)


def _delete(client, gid):
    return client.delete(f"/api/v1/stock-groups/{gid}")


def _list(client):
    return client.get("/api/v1/stock-groups").json()["stock_groups"]


def _new_item(client, name, **body):
    return client.post("/api/v1/stock-items", json={"name": name, **body})


def _made_item(client, name, **body):
    r = _new_item(client, name, **body)
    assert r.status_code == 201, r.text
    return r.json()["item"]


def _s1(client, **params):
    r = client.get("/api/v1/stock-items", params=params)
    assert r.status_code == 200, r.text
    return r.json()["stock"]


def test_crud_shapes_counts_and_audits(client, engine):
    _o, company_id, _fy = _books(client)
    steel = _group(client, "  Steel ", hsn_sac="7216", gst_rate="18.00")
    assert set(steel) == SG_KEYS
    assert (steel["name"], steel["parent_id"], steel["hsn_sac"],
            steel["gst_rate"]) == ("Steel", None, "7216", "18")
    angles = _group(client, "angles", parent_id=steel["id"])
    assert (angles["hsn_sac"], angles["gst_rate"]) == (None, None)
    _made_item(client, "L 50", group_id=steel["id"])
    rows = _list(client)
    assert [(g["name"], g["item_count"], g["child_count"]) for g in rows] == [
        ("angles", 0, 0), ("Steel", 1, 1)]

    r = _patch(client, angles["id"],
               {"name": "Angles", "gst_rate": "5", "parent_id": None})
    assert r.status_code == 200, r.text
    assert (r.json()["stock_group"]["name"], r.json()["stock_group"]["gst_rate"],
            r.json()["stock_group"]["parent_id"]) == ("Angles", "5", None)
    r = _patch(client, angles["id"], {"gst_rate": None, "hsn_sac": ""})
    assert r.json()["stock_group"]["gst_rate"] is None
    assert _patch(client, angles["id"], {"name": "Angles"}).status_code == 200
    assert _delete(client, angles["id"]).status_code == 204
    assert [len(_audits(engine, company_id, f"stock_group.{a}"))
            for a in ("create", "update", "delete")] == [2, 2, 1]


def test_refusals(client):
    _books(client)
    steel = _group(client, "Steel")
    angles = _group(client, "Angles", parent_id=steel["id"])
    for r in (_create(client, name="STEEL"),
              _patch(client, angles["id"], {"name": " steel "})):
        assert (r.status_code, r.json()["detail"]) == (
            409, 'A stock group named "Steel" already exists')
    for target in (steel["id"], angles["id"]):
        r = _patch(client, steel["id"], {"parent_id": target})
        assert (r.status_code, r.json()["detail"]) == (
            422, "A group can't move under itself")
    for body in ({"name": " "}, {"name": "x" * 121}, {"name": None},
                 {"name": "X", "hsn_sac": "12"}, {"name": "X", "gst_rate": "7"},
                 {"name": "X", "parent_id": str(uuid.uuid4())},
                 {"name": "X", "parent_id": "nope"},
                 {"name": "X", "colour": "red"}):
        assert _create(client, **body).status_code == 422, body
    for gid in (str(uuid.uuid4()), "nope"):
        assert _patch(client, gid, {"name": "y"}).status_code == 404
        assert _delete(client, gid).status_code == 404
        assert client.get("/api/v1/stock-items",
                          params={"group_id": gid}).status_code == 404
    r = _delete(client, steel["id"])                          # a sub-group
    assert (r.status_code, r.json()["detail"]) == (409, NOT_EMPTY)
    item = _made_item(client, "L 50", gst_rate="18", group_id=angles["id"])
    r = _delete(client, angles["id"])                         # an item
    assert (r.status_code, r.json()["detail"]) == (409, NOT_EMPTY)
    assert client.patch(f"/api/v1/stock-items/{item['id']}",
                        json={"group_id": None}).status_code == 200
    assert _delete(client, angles["id"]).status_code == 204


def test_copy_on_create_defaults(client):
    _books(client)
    top = _group(client, "Steel", hsn_sac="7216", gst_rate="18")
    mid = _group(client, "Angles", parent_id=top["id"], gst_rate="5")
    leaf = _group(client, "Small", parent_id=mid["id"])

    item = _made_item(client, "A", group_id=top["id"])
    assert (item["gst_rate"], item["hsn_sac"], item["group_id"],
            item["group_name"]) == ("18", "7216", top["id"], "Steel")
    # nearest ancestor, field by field
    item = _made_item(client, "B", group_id=leaf["id"])
    assert (item["gst_rate"], item["hsn_sac"], item["group_name"]) == (
        "5", "7216", "Small")
    # the body's own values win; a present null HSN stays null
    item = _made_item(client, "C", group_id=top["id"], gst_rate="5",
                      hsn_sac=None)
    assert (item["gst_rate"], item["hsn_sac"]) == ("5", None)
    # the required-GST rule applies to the result
    plain = _group(client, "Plain")
    for r in (_new_item(client, "D", group_id=plain["id"]),
              _new_item(client, "E"),
              _new_item(client, "F", group_id=top["id"], gst_rate=None)):
        assert r.status_code == 422, r.text
    for bad in (str(uuid.uuid4()), "nope", 5):
        r = _new_item(client, "G", gst_rate="5", group_id=bad)
        assert (r.status_code, r.json()["detail"]) == (422, UNKNOWN_GROUP)
    assert _made_item(client, "H", gst_rate="5", group_id=None)[
        "group_id"] is None


def test_group_edits_and_moves_never_change_items(client):
    _books(client)
    a = _group(client, "A", hsn_sac="7216", gst_rate="18")
    b = _group(client, "B", hsn_sac="8528", gst_rate="28")
    item = _made_item(client, "Rod", group_id=a["id"])
    assert _patch(client, a["id"], {"gst_rate": "5", "hsn_sac": "7308"}
                  ).status_code == 200
    [row] = _s1(client)["items"]
    assert (row["gst_rate"], row["hsn_sac"]) == ("18", "7216")
    r = client.patch(f"/api/v1/stock-items/{item['id']}",
                     json={"group_id": b["id"]})
    assert r.status_code == 200, r.text
    got = r.json()["item"]
    assert (got["group_name"], got["gst_rate"], got["hsn_sac"]) == (
        "B", "18", "7216")
    r = client.patch(f"/api/v1/stock-items/{item['id']}",
                     json={"group_id": str(uuid.uuid4())})
    assert (r.status_code, r.json()["detail"]) == (422, UNKNOWN_GROUP)


def test_group_filter_includes_descendants(client):
    _books(client)
    top = _group(client, "Steel")
    leaf = _group(client, "Angles", parent_id=top["id"])
    other = _group(client, "Paint")
    for name, gid in (("in top", top["id"]), ("in leaf", leaf["id"]),
                      ("in other", other["id"]), ("loose", None)):
        _made_item(client, name, gst_rate="18", group_id=gid)
    names = lambda **p: [i["name"] for i in _s1(client, **p)["items"]]
    assert names(group_id=top["id"]) == ["in leaf", "in top"]
    assert names(group_id=leaf["id"]) == ["in leaf"]
    assert len(names()) == 4


def test_stock_off(client, engine):
    _o, company_id, _fy = _books(client)
    steel = _group(client, "Steel")
    with engine.begin() as c:
        c.execute(text("UPDATE companies SET stock_enabled = false "
                       "WHERE id = :c"), {"c": company_id})
    r = _create(client, name="Paint")
    assert (r.status_code, r.json()["detail"]) == (
        409, "Stock is turned off for this company")
    assert [g["id"] for g in _list(client)] == [steel["id"]]   # as items do


def test_other_company_cannot_see_or_use_a_group(client):
    org_id, _co, _fy = _books(client)
    steel = _group(client, "Steel", gst_rate="18")
    client.post(f"/api/v1/orgs/{org_id}/companies",
                json={"name": "Co B", "gstin": GSTIN_B})
    assert _list(client) == []
    assert _patch(client, steel["id"], {"name": "x"}).status_code == 404
    assert _delete(client, steel["id"]).status_code == 404
    assert _create(client, name="Sub", parent_id=steel["id"]).status_code == 422
    assert _new_item(client, "Rod", group_id=steel["id"]).status_code == 422


@pytest.mark.parametrize("role,code", [("data_entry_operator", 403),
                                       ("auditor", 403), ("accountant", 201)])
def test_permissions(client, role, code):
    org_id, company_id, _fy = _books(client)
    steel = _group(client, "Steel")
    _item(client)
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "w@x.com",
                      "grants": [{"company_id": company_id, "role": role}]})
    w = _new_client(client)
    _signin(w, "w", "w@x.com")
    assert w.get("/api/v1/stock-groups").status_code == 200
    assert _create(w, name="Paint").status_code == code
    if code == 403:
        assert _patch(w, steel["id"], {"name": "x"}).status_code == 403
        assert _delete(w, steel["id"]).status_code == 403
