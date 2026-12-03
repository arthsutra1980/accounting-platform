"""Plan 0012b BE3 — inbox stock payloads (T1, T2) + mappings API (T3–T6) over
HTTP: statuses per line, permissions per role, audits, company scoping, the
query count of the list, and create-item-from-line.
"""
from __future__ import annotations

import itertools
import uuid

from sqlalchemy import event, text

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from shared.models import Invoice, LineItem
from test_accounting_api import _create_fy, _new_client, _signin
from test_bridge_route import (SELLER_GSTIN, _extractor, _items,
                               _org_two_companies)

DOCS = "/api/v1/documents"
MAPS = "/api/v1/stock-mappings"
_n = itertools.count(1)

T1_STOCK_KEYS = {"status", "via", "description_key", "stock_item_id",
                 "stock_item_name", "stock_item_unit", "mapping_id",
                 "mapping_party_id", "can_add_mapping", "can_change_mapping",
                 "message"}
T5_KEYS = {"id", "description_key", "party_id", "party_name", "stock_item_id",
           "stock_item_name", "updated_at", "updated_by_name",
           "created_by_name", "source_document_id"}


def L(desc, qty=10, unit="KGS", rate=5.0, hsn="7216", gst=18.0, **kw):
    amount = kw.pop("amount", None if qty is None or rate is None
                    else qty * rate)
    return LineItem(description=desc, hsn_sac=hsn, quantity=qty, unit=unit,
                    rate=rate, amount=amount, taxable_value=amount,
                    gst_rate=gst, **kw)


def invoice(*items, party="Bharat Steels", gstin=SELLER_GSTIN):
    n = next(_n)
    return Invoice(
        source_file="inv.pdf", direction="purchase", party_gstin=gstin,
        party_name=party, invoice_number=f"INV-{n}", invoice_date="2026-04-10",
        items=list(items),
        taxable_total=sum(i.amount or 0 for i in items))


def send(client, *invoices):
    """Upload (distinct bytes each time) with the reader returning ``invoices``."""
    client.app.dependency_overrides[deps.get_extractor] = (
        lambda: _extractor(list(invoices)))
    r = client.post("/api/v1/extract", files={"files": (
        "inv.pdf", b"%PDF-1.4 fake " + str(next(_n)).encode(),
        "application/pdf")})
    assert r.status_code == 202, r.text
    return r.json()["documents"][0]["id"]


def env(client):
    org, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    _create_fy(client)
    return org, a, b


def item(client, name="MS Angle 40x40", unit="KGS", **kw):
    body = {"name": name, "gst_rate": "18", "unit": unit}
    body.update(kw)
    r = client.post("/api/v1/stock-items", json=body)
    assert r.status_code == 201, r.text
    return r.json()["item"]


def put(client, desc, item_id, party_id=None, document_id=None):
    return client.put(MAPS, json={"description": desc, "stock_item_id": item_id,
                                  "party_id": party_id,
                                  "document_id": document_id})


def detail(client, doc):
    r = client.get(f"{DOCS}/{doc}")
    assert r.status_code == 200, r.text
    return r.json()


def lines(client, doc, inv=0):
    return detail(client, doc)["invoices"][inv]["items"]


def _party(client, name):
    r = client.post("/api/v1/parties", json={"party_type": "supplier", "state_code": "07",
                                             "name": name})
    assert r.status_code in (200, 201), r.text
    party = r.json()["party"]
    return party["party_id"]


def clerk(client, org, company, role="data_entry_operator"):
    client.post(f"/api/v1/orgs/{org}/invitations",
                json={"email": f"{role}@x.com",
                      "grants": [{"company_id": company, "role": role}]})
    w = _new_client(client)
    _signin(w, role, f"{role}@x.com")
    w.post("/api/v1/session/active-company", json={"company_id": company})
    return w


def audits(engine, org, company, action):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, uuid.UUID(org), uuid.UUID(company))
        return s.execute(text(
            "SELECT before_json, after_json, actor_user_id FROM audit_logs "
            "WHERE action = :a ORDER BY created_at"), {"a": action}).all()


# --- T1 -----------------------------------------------------------------------
def test_t1_status_per_line_and_via(client):
    org, a, _b = env(client)
    angle = item(client)                                   # KGS
    nos_item = item(client, "Bolt M8", unit="NOS")
    doc = send(client, invoice(
        L("MS ANGLE 40 X 40"),                              # 0 matched · name
        L("Angle iron 40mm"),                               # 1 matched · mapping
        L("Service charges", hsn="9983"),                   # 2 not_stock · sac
        L("Mystery goods"),                                 # 3 needs_item
        L("Bolt M8", unit="KGS"),                           # 4 needs_unit
        L("MS Angle 40x40", qty=None, amount=100),          # 5 needs_qty
        L("Packing"),                                       # 6 not_stock · mapping
        L("   ", hsn="7216")))                              # 7 needs_item (empty)
    assert put(client, "angle iron 40mm", angle["id"]).status_code == 200
    assert put(client, "Packing", None).status_code == 200
    d = detail(client, doc)
    [inv] = d["invoices"]
    items = inv["items"]
    assert all(set(i["stock"]) == T1_STOCK_KEYS for i in items)
    got = [(i["stock"]["status"], i["stock"]["via"]) for i in items]
    assert got == [("matched", "name"), ("matched", "mapping"),
                   ("not_stock", "sac"), ("needs_item", None),
                   ("needs_unit", "name"), ("needs_qty", "name"),
                   ("not_stock", "mapping"), ("needs_item", None)]
    s0 = items[0]["stock"]
    assert (s0["description_key"], s0["stock_item_id"], s0["stock_item_name"],
            s0["stock_item_unit"], s0["mapping_id"], s0["message"]) == (
        "ms angle 40x40", angle["id"], "MS Angle 40x40", "KGS", None, None)
    s1 = items[1]["stock"]
    assert s1["mapping_id"] and s1["mapping_party_id"] is None
    assert items[3]["stock"]["can_add_mapping"] is True
    assert items[3]["stock"]["can_change_mapping"] is True   # org admin
    assert items[3]["stock"]["message"]
    assert items[4]["stock"]["message"] == (
        "Invoice says KGS; the item is in NOS — fix the unit on the line or "
        "choose another item")
    assert items[4]["stock"]["stock_item_id"] == nos_item["id"]
    assert items[5]["stock"]["message"] == "Enter the quantity"
    assert items[7]["stock"]["message"] == "This line has no description"
    assert items[0]["stock"]["can_add_mapping"] is False
    # party unknown → null, no live draft; after the bridge it exists
    assert (inv["party_id"], inv["has_live_draft"]) == (None, False)
    # the bridge refuses an invoice with unresolved lines → still no draft
    [blocked] = _items(client, doc)
    assert blocked["error_code"] == "STOCK_UNRESOLVED"
    assert detail(client, doc)["invoices"][0]["has_live_draft"] is False
    _party(client, "Bharat Steels")
    inv = detail(client, doc)["invoices"][0]
    assert inv["party_id"] and inv["has_live_draft"] is False


def test_t1_party_mapping_and_flags_by_role(client):
    org, a, _b = env(client)
    angle = item(client)
    doc = send(client, invoice(L("Service charges", hsn="7216")))
    [_it] = lines(client, doc)
    _party(client, "Bharat Steels")
    pid = detail(client, doc)["invoices"][0]["party_id"]
    r = put(client, "Service charges", None, party_id=pid, document_id=doc)
    assert r.status_code == 200, r.text
    s = lines(client, doc)[0]["stock"]
    assert (s["status"], s["via"], s["mapping_party_id"]) == (
        "not_stock", "mapping_party", pid)
    w = clerk(client, org, a)
    s = lines(w, doc)[0]["stock"]
    assert (s["can_add_mapping"], s["can_change_mapping"]) == (False, False)
    other = send(client, invoice(L("Mystery"), party="Other Co",
                                 gstin=SELLER_GSTIN.replace("A1Z", "B1Z")[:14]
                                 + "0"))   # unknown party; gstin invalid → name
    s = lines(w, other)[0]["stock"]
    assert (s["status"], s["can_add_mapping"], s["can_change_mapping"]) == (
        "needs_item", True, False)
    # a party-scoped mapping does not apply to another party's invoice
    other2 = send(client, invoice(L("Service charges", hsn="7216"),
                                  party="Third Co", gstin=""))
    assert lines(client, other2)[0]["stock"]["status"] == "needs_item"
    assert angle                                            # (unused item ok)


def test_t1_stock_disabled_and_non_invoice(client, engine):
    org, a, _b = env(client)
    item(client)
    doc = send(client, invoice(L("MS Angle 40x40")))
    assert lines(client, doc)[0]["stock"]["status"] == "matched"
    with engine.begin() as c:
        c.execute(text("UPDATE companies SET stock_enabled = false "
                       "WHERE id = :c"), {"c": a})
    s = lines(client, doc)[0]["stock"]
    assert (s["status"], s["via"], s["can_change_mapping"]) == (
        "not_stock", "disabled", False)
    row = next(d for d in client.get(DOCS).json()["documents"]
               if d["id"] == doc)
    assert row["has_new_item"] is None


# --- T2 -----------------------------------------------------------------------
def test_t2_has_new_item_and_flat_query_count(client, engine):
    org, a, _b = env(client)
    angle = item(client)
    d1 = send(client, invoice(L("MS Angle 40x40")))
    d2 = send(client, invoice(L("MS Angle 40x40"), L("Brand new")))
    rows = {r["id"]: r for r in client.get(DOCS).json()["documents"]}
    assert (rows[d1]["has_new_item"], rows[d2]["has_new_item"]) == (False, True)

    def run():
        n = {"c": 0}

        def count(*_a, **_k):
            n["c"] += 1
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert client.get(DOCS).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return n["c"]

    def bulk_docs(k):
        reading = {"invoices": [Invoice(
            source_file="x.pdf", direction="purchase", party_name="Bulk Co",
            invoice_number=f"B-{uuid.uuid4().hex[:6]}",
            items=[L(f"Bulk item {j}") for j in range(100)]
        ).model_dump()]}
        with make_session_factory(engine)() as s, s.begin():
            set_rls_context(s, uuid.UUID(org), uuid.UUID(a))
            for i in range(k):
                repo.SqlDocumentRepo(s).create(
                    org_id=uuid.UUID(org), company_id=uuid.UUID(a),
                    filename=f"b{i}.pdf", status="extracted",
                    extraction_json=reading)

    def bulk_maps(k):
        with make_session_factory(engine)() as s, s.begin():
            set_rls_context(s, uuid.UUID(org), uuid.UUID(a))
            for i in range(k):
                repo.SqlStockMappingRepo(s).upsert(
                    org_id=uuid.UUID(org), company_id=uuid.UUID(a),
                    party_id=None, description_key=f"bulk item {i}",
                    stock_item_id=uuid.UUID(angle["id"]),
                    source_document_id=None, actor_user_id=None)

    base = run()
    bulk_docs(48)                                  # 2 + 48 = 50 documents
    assert run() == base
    bulk_maps(100)
    assert run() == base
    rows = client.get(DOCS).json()["documents"]
    assert len(rows) == 50 and sum(1 for r in rows if r["has_new_item"]) == 1


# --- T3 / T4 / T5 ---------------------------------------------------------------
def test_t3_upsert_replaced_noop_and_audit(client, engine):
    org, a, _b = env(client)
    one, two = item(client), item(client, "Angle B")
    doc = send(client, invoice(L("Angle iron 40mm")))
    r = put(client, "Angle  IRON 40mm", one["id"], document_id=doc)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"mapping", "replaced"} and body["replaced"] is None
    m = body["mapping"]
    assert set(m) == T5_KEYS
    assert (m["description_key"], m["party_id"], m["stock_item_name"],
            m["source_document_id"]) == ("angle iron 40mm", None,
                                         "MS Angle 40x40", doc)
    assert m["updated_by_name"] and m["created_by_name"]
    # same target → no-op: no new audit row, replaced null
    r = put(client, "angle iron 40mm", one["id"])
    assert r.status_code == 200 and r.json()["replaced"] is None
    assert len(audits(engine, org, a, "stock_mapping.set")) == 1
    # change → replaced = the row before
    r = put(client, "angle iron 40mm", two["id"])
    assert r.json()["replaced"]["stock_item_id"] == one["id"]
    assert r.json()["mapping"]["id"] == m["id"]
    r = put(client, "angle iron 40mm", None)                # → not stock
    assert r.json()["mapping"]["stock_item_id"] is None
    rows = audits(engine, org, a, "stock_mapping.set")
    assert len(rows) == 3
    before, after, actor = rows[1]
    assert before["stock_item_id"] == one["id"]
    assert after["stock_item_id"] == two["id"]
    assert after["description"] == "angle iron 40mm" and actor
    assert rows[0][1]["document_id"] == doc
    assert len(client.get(MAPS).json()["mappings"]) == 1


def test_t3_validation_and_scoping(client):
    org, a, b = env(client)
    angle = item(client)
    doc = send(client, invoice(L("x")))
    pid = _party(client, "P One")
    good = {"description": "x", "stock_item_id": angle["id"], "party_id": None,
            "document_id": None}
    for bad in ({**good, "extra": 1}, {k: v for k, v in good.items()
                                       if k != "party_id"},
                {**good, "description": "   "}, {**good, "description": "é" * 501},
                {**good, "description": 5}, "x", None):
        r = client.put(MAPS, json=bad)
        assert r.status_code == 422, (bad, r.text)
    assert client.put(MAPS, json={**good, "description": "   "}
                      ).json()["detail"] == "Description is empty"
    ghost = str(uuid.uuid4())
    for k in ("stock_item_id", "party_id", "document_id"):
        assert client.put(MAPS, json={**good, k: ghost}).status_code == 404
        assert client.put(MAPS, json={**good, k: "nope"}).status_code == 404
    assert client.put(MAPS, json={**good, "party_id": pid}).status_code == 200
    # another company's item / party / document → 404
    client.post("/api/v1/session/active-company", json={"company_id": b})
    _create_fy(client)
    for k, v in (("stock_item_id", angle["id"]), ("party_id", pid),
                 ("document_id", doc)):
        assert client.put(MAPS, json={**good, k: v}).status_code == 404, k
    assert client.get(MAPS).json()["mappings"] == []        # B sees none of A's


def test_t3_clerk_rules(client):
    org, a, _b = env(client)
    angle = item(client)
    doc = send(client, invoice(L("MS Angle 40x40"), L("Unknown thing")))
    w = clerk(client, org, a)
    # adds for a needs_item key → ok; overwriting it → 403; matched key → 403
    assert put(w, "Unknown thing", angle["id"], document_id=doc
               ).status_code == 200
    r = put(w, "Unknown thing", None)
    assert r.status_code == 403
    assert r.json()["detail"] == "Only an accountant can change an existing mapping"
    assert put(w, "MS Angle 40x40", None).status_code == 403   # name-matched line
    assert put(w, "Unknown thing", angle["id"]).status_code == 200   # no-op ok
    # …but an accountant-level user may override
    assert put(client, "MS Angle 40x40", None).status_code == 200
    # T4: clerk cannot delete
    mid = client.get(MAPS).json()["mappings"][0]["id"]
    assert w.delete(f"{MAPS}/{mid}").status_code == 403


def test_t4_t5_delete_list_filters_and_scoping(client, engine):
    org, a, b = env(client)
    one, two = item(client), item(client, "Angle B")
    pid = _party(client, "P One")
    put(client, "bravo", one["id"])
    put(client, "alpha", two["id"], party_id=pid)
    put(client, "alpha", one["id"])
    put(client, "charlie", None)
    rows = client.get(MAPS).json()["mappings"]
    assert [(r["description_key"], r["party_name"]) for r in rows] == [
        ("alpha", None), ("alpha", "P One"), ("bravo", None), ("charlie", None)]
    assert all(set(r) == T5_KEYS for r in rows)
    q = lambda **p: [r["description_key"] for r in
                     client.get(MAPS, params=p).json()["mappings"]]
    assert q(stock_item_id=one["id"]) == ["alpha", "bravo"]
    assert q(not_stock="true") == ["charlie"]
    assert q(party_id=pid) == ["alpha"]
    assert client.get(MAPS, params={"stock_item_id": str(uuid.uuid4())}
                      ).status_code == 404
    mid = rows[0]["id"]
    assert client.delete(f"{MAPS}/{mid}").status_code == 204
    assert client.delete(f"{MAPS}/{mid}").status_code == 404
    assert client.delete(f"{MAPS}/garbage").status_code == 404
    a_audit = audits(engine, org, a, "stock_mapping.delete")
    assert len(a_audit) == 1 and a_audit[0][0]["description_key"] == "alpha"
    assert a_audit[0][1] is None
    other = rows[1]["id"]
    client.post("/api/v1/session/active-company", json={"company_id": b})
    assert client.delete(f"{MAPS}/{other}").status_code == 404
    # auditor may read (reports:read) but not write
    org_id = org
    aud = clerk(client, org_id, b, role="auditor")
    assert aud.get(MAPS).status_code == 200
    assert aud.delete(f"{MAPS}/{other}").status_code == 403
    assert put(aud, "z", None).status_code == 403


# --- T6 -----------------------------------------------------------------------
def t6(client, doc, body, inv=0, line=0):
    return client.post(f"{DOCS}/{doc}/invoices/{inv}/items/{line}/stock-item",
                       json=body)


def test_t6_create_item_from_line(client, engine):
    org, a, _b = env(client)
    doc = send(client, invoice(
        L("MS ANGLE 40 X 40", unit="Kg", hsn="7216", gst=18.0),
        L("Odd thing", gst=17.0, hsn="12"),
        L("x" * 130)))
    key = "ms angle 40x40"
    r = t6(client, doc, {"description_key": key, "party_scoped": False})
    assert r.status_code == 201, r.text
    out = r.json()
    assert set(out) == {"item", "mapping"} and set(out["mapping"]) == T5_KEYS
    it = out["item"]
    assert (it["name"], it["unit"], it["hsn_sac"], it["gst_rate"]) == (
        "MS ANGLE 40 X 40", "KGS", "7216", "18")
    assert out["mapping"]["stock_item_id"] == it["id"]
    assert out["mapping"]["source_document_id"] == doc
    assert lines(client, doc)[0]["stock"]["status"] == "matched"
    assert len(audits(engine, org, a, "stock_item.create")) == 1
    assert len(audits(engine, org, a, "stock_mapping.set")) == 1
    # defaults: NOS, no HSN (not 4/6/8 digits), GST 17 not allowed → 422
    r = t6(client, doc, {"description_key": "odd thing"}, line=1)
    assert (r.status_code, r.json()["detail"]) == (
        422, "Choose a GST rate for this item")
    r = t6(client, doc, {"description_key": "odd thing", "gst_rate": "5",
                         "name": "Odd", "unit": "box"}, line=1)
    assert r.status_code == 201, r.text
    assert (r.json()["item"]["unit"], r.json()["item"]["hsn_sac"]) == ("BOX", None)
    # > 120-char derived name
    r = t6(client, doc, {"description_key": "x" * 120}, line=2)
    assert (r.status_code, r.json()["detail"]) == (
        422, "Give the item a shorter name")


def test_t6_guards(client, engine):
    org, a, b = env(client)
    first = item(client, "Taken")
    doc = send(client, invoice(L("Alpha"), L("Taken"), L("Beta")),
               invoice(L("Gamma")))
    ok = {"description_key": "alpha"}
    # indices
    for path in ("/invoices/-1/items/0", "/invoices/0/items/-1",
                 "/invoices/0/items/9", "/invoices/5/items/0",
                 "/invoices/x/items/0", "/invoices/0/items/1.5"):
        r = client.post(f"{DOCS}/{doc}{path}/stock-item", json=ok)
        assert r.status_code == 404, path
    assert t6(client, str(uuid.uuid4()), ok).status_code == 404
    assert t6(client, doc, {**ok, "bogus": 1}).status_code == 422
    assert t6(client, doc, {"party_scoped": False}).status_code == 422
    assert t6(client, doc, {**ok, "party_scoped": "yes"}).status_code == 422
    # stale key
    r = t6(client, doc, {"description_key": "something else"})
    assert (r.status_code, r.json()["detail"]) == (
        409, "The reading changed — refresh and try again")
    # party not created yet → party_scoped 422
    r = t6(client, doc, {**ok, "party_scoped": True})
    assert (r.status_code, r.json()["detail"]) == (
        422, "This invoice's party doesn't exist yet; map for all parties")
    # name clash → 409 and nothing created (line 1 'Taken' already an item,
    # so use a clerk-visible clash: create item named like line 2)
    item(client, "Beta")
    # 'Beta' now matches by name → needs no item; a clash needs another key:
    clash = send(client, invoice(L("Beta  ")))
    r = t6(client, doc, {"description_key": "gamma", "name": "taken"},
           inv=1, line=0)
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    assert [i["name"] for i in client.get("/api/v1/stock-items"
            ).json()["stock"]["items"]].count("Taken") == 1
    assert client.get(MAPS).json()["mappings"] == []
    assert first and clash
    # discarded document → 409
    assert client.delete(f"{DOCS}/{doc}").status_code == 204
    r = t6(client, doc, ok)
    assert r.status_code == 409 and "discarded" in r.json()["detail"]
    # another company's document → 404
    client.post("/api/v1/session/active-company", json={"company_id": b})
    assert t6(client, clash, {"description_key": "beta"}).status_code == 404


def test_t6_stock_off_party_scope_and_clerk(client, engine):
    org, a, _b = env(client)
    angle = item(client)
    doc = send(client, invoice(L("Svc"), L("MS Angle 40x40")))
    _party(client, "Bharat Steels")                       # party now exists
    w = clerk(client, org, a)
    # clerk: matched line → 403; needs_item line → 201, party scoped
    assert t6(w, doc, {"description_key": "ms angle 40x40"}, line=1
              ).status_code == 403
    r = t6(w, doc, {"description_key": "svc", "party_scoped": True,
                    "name": "Service item"}, line=0)
    assert r.status_code == 201, r.text
    pid = detail(client, doc)["invoices"][0]["party_id"]
    assert r.json()["mapping"]["party_id"] == pid
    # an accountant-level user may create an item on a matched line (override)
    assert t6(client, doc, {"description_key": "ms angle 40x40",
                            "name": "Angle 2"}, line=1).status_code == 201
    assert angle
    with engine.begin() as c:
        c.execute(text("UPDATE companies SET stock_enabled = false "
                       "WHERE id = :c"), {"c": a})
    r = t6(client, doc, {"description_key": "svc"}, line=0)
    assert r.status_code == 409 and "turned off" in r.json()["detail"]


def test_role_table_over_http(client):
    """S2 / T3 / T4 / T6 / T5 for every invitable role (platform_admin is
    covered by the permission-table unit test)."""
    org, a, _b = env(client)
    angle = item(client)
    expect = {  # role: (stock:write, masters:write)
        "data_entry_operator": (True, False), "accountant": (True, True),
        "ca_professional": (True, True), "business_owner": (True, True),
        "finance_manager": (True, True), "auditor": (False, False)}
    for role, (stock_w, masters_w) in expect.items():
        w = clerk(client, org, a, role=role)
        doc = send(client, invoice(L(f"New {role}"), L(f"Fresh {role}")))
        assert w.get(MAPS).status_code == 200, role
        r = put(w, f"New {role}", angle["id"], document_id=doc)
        assert r.status_code == (200 if stock_w else 403), (role, r.text)
        r = t6(w, doc, {"description_key": f"fresh {role}".replace("_", " ")},
               line=1)
        assert r.status_code == (201 if stock_w else 403), (role, r.text)
        r = w.post("/api/v1/stock-items",
                   json={"name": f"S2 {role}", "gst_rate": "5"})
        assert r.status_code == (201 if stock_w else 403), (role, r.text)
        mid = client.get(MAPS, params={"stock_item_id": angle["id"]}
                         ).json()["mappings"]
        target = mid[0]["id"] if mid else str(uuid.uuid4())
        r = w.delete(f"{MAPS}/{target}")
        if masters_w and mid:
            assert r.status_code == 204, (role, r.text)
        elif not masters_w:
            assert r.status_code == 403, (role, r.status_code)


def test_t3_concurrent_upserts_leave_one_row(client):
    import threading
    org, a, _b = env(client)
    one, two = item(client), item(client, "Angle B")
    c2 = _new_client(client)
    _signin(c2, "admin", "admin@x.com")
    c2.post("/api/v1/session/active-company", json={"company_id": a})
    out, barrier = [], threading.Barrier(2)

    def go(c, it):
        barrier.wait(timeout=10)
        out.append(put(c, "Race key", it["id"]).status_code)

    ts = [threading.Thread(target=go, args=(c, it))
          for c, it in ((client, one), (c2, two))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [200, 200]
    rows = client.get(MAPS).json()["mappings"]
    assert len(rows) == 1 and rows[0]["description_key"] == "race key"
