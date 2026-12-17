"""Plan 0023 BE-B2 — configurable per-company storage limits (AC8): the
migration, the one resolver, the admin routes, ``/company/storage`` and the
upload guard. Fixtures F-J and F-L."""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text

from _admin_helpers import committed
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import set_rls_context
from app.ports import dto
from app.services import storage_quota
from test_cash_bank_backfill_migration import _cfg
from test_documents import _org_two_companies
from test_stock_migration import throwaway_db_url  # noqa: F401  (fixture)
from test_upload_security import _post

API = "/api/v1/admin"
MIB, GIB = 1024 ** 2, 1024 ** 3
WHY = "plan change"


# --- resolver ------------------------------------------------------------------
def _company(mode="default", limit=None):
    return dto.Company(
        id=uuid.uuid4(), org_id=uuid.uuid4(), name="C", gstin="",
        state_code="27", pan="", registration_type="Regular", address="",
        pincode="", stock_enabled=True, fy_start=None,
        storage_limit_mode=mode, storage_limit_bytes=limit)


@pytest.mark.parametrize("company,default,expected", [
    (_company("unlimited"), GIB, (None, "company_unlimited")),
    (_company("custom", 2 * GIB), GIB, (2 * GIB, "company_custom")),
    (_company("custom", 2 * GIB), None, (2 * GIB, "company_custom")),
    (_company(), GIB, (GIB, "platform_default")),
    (_company(), None, (None, "none")),
])
def test_effective_limit_covers_every_source(company, default, expected):
    settings = storage_quota.StorageSettings(default, 80)
    assert storage_quota.effective_limit(company, settings) == expected


# --- migration -----------------------------------------------------------------
def test_migration_up_down_up_seeds_no_limit(throwaway_db_url):  # noqa: F811
    from alembic import command
    cfg = _cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "f4b8d2a6c9e3")
    with engine.connect() as c:
        assert c.execute(text(
            "SELECT to_regclass('platform_settings')")).scalar() is None
    command.upgrade(cfg, "head")
    command.check(cfg)                      # models == schema
    with engine.connect() as c:
        assert c.execute(text(
            "SELECT value FROM platform_settings WHERE key = 'storage'"
        )).scalar() == {"default_limit_bytes": None, "warn_percent": 80}
    engine.dispose()


# --- API -----------------------------------------------------------------------
class World:
    def __init__(self, client, engine):
        self.client, self.engine = client, engine
        org, a, b = _org_two_companies(client)
        self.org, self.c, self.other = org, a, b
        client.post("/api/v1/session/active-company", json={"company_id": a})
        me = client.get("/api/v1/auth/me").json()
        self.user_id = me["user"]["id"]
        with committed(engine) as s:
            repo.SqlUserRepo(s).set_platform_admin(uuid.UUID(self.user_id), True)
        self.n = 0

    def holding(self, size, company=None):
        """Make the company hold exactly ``size`` bytes of stored originals."""
        company = company or self.c
        with committed(self.engine) as s:
            set_rls_context(s, uuid.UUID(self.org), uuid.UUID(company))
            s.execute(text("DELETE FROM documents"))
            d = repo.SqlDocumentRepo(s).create(
                org_id=uuid.UUID(self.org), company_id=uuid.UUID(company),
                filename="old.pdf", storage_ref="local:old",
                status="extracted", extraction_json=None)
            s.execute(text("UPDATE documents SET byte_size = :n WHERE id = :i"),
                      {"n": size, "i": d.id})

    def upload(self, *sizes):
        files = []
        for size in sizes:
            self.n += 1                      # a new file every time
            head = f"%PDF-1.4 {self.n} ".encode()
            files.append((f"f{self.n}.pdf", head + b"0" * (size - len(head)),
                          "application/pdf"))
        return _post(self.client, "/api/v1/extract", *files)

    def documents(self):
        return len(self.client.get("/api/v1/documents").json()["documents"])

    def default(self, value):
        return self.client.patch(f"{API}/settings/storage", json={
            "default_limit_bytes": value, "reason": WHY})

    def limit(self, mode, limit_bytes=None, company=None):
        body = {"mode": mode, "reason": WHY}
        if limit_bytes is not None:
            body["limit_bytes"] = limit_bytes
        return self.client.patch(
            f"{API}/companies/{company or self.c}/storage-limit", json=body)

    def mine(self):
        return self.client.get("/api/v1/company/storage").json()

    def audit(self, action):
        return self.client.get(
            f"{API}/audit", params={"action": action}).json()["items"]


@pytest.fixture()
def w(client, engine):
    return World(client, engine)


def test_limits_from_no_limit_to_custom_and_back(w):                  # F-J
    r = w.client.get(f"{API}/settings/storage")
    assert r.status_code == 200
    body = r.json()
    assert datetime.fromisoformat(body.pop("updated_at"))
    assert body == {"default_limit_bytes": None, "warn_percent": 80,
                    "updated_by_email": None}
    w.holding(5 * GIB - 1000)
    assert w.upload(2000).status_code == 202            # no limit yet
    assert w.mine() == {"used_bytes": 5 * GIB + 1000, "limit_bytes": None,
                        "percent": None, "warn_percent": 80}

    r = w.default(5 * GIB)
    assert r.status_code == 200, r.text
    assert r.json()["default_limit_bytes"] == 5 * GIB
    assert r.json()["updated_by_email"]
    w.holding(5 * GIB - 1000)
    before = w.documents()
    r = w.upload(600, 600)                              # the batch, not a file
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail == {
        "code": "storage_limit_reached", "used_bytes": 5 * GIB - 1000,
        "limit_bytes": 5 * GIB,
        "message": "This company has reached its storage limit (5 GB of 5 GB)."
                   " Ask your administrator to free space or raise the limit."}
    assert w.documents() == before                      # nothing stored
    assert w.upload(500).status_code == 202

    w.holding(5 * GIB - 1000)
    r = w.limit("custom", 10 * GIB)
    assert r.status_code == 200, r.text
    assert (r.json()["effective_limit_bytes"], r.json()["limit_source"],
            r.json()["over_limit"]) == (10 * GIB, "company_custom", False)
    assert w.upload(2000).status_code == 202
    assert w.limit("unlimited").status_code == 200
    w.holding(50 * GIB)
    assert w.upload(2000).status_code == 202
    assert w.mine()["limit_bytes"] is None
    r = w.limit("default")
    assert (r.json()["limit_source"], r.json()["limit_bytes"],
            r.json()["over_limit"]) == ("platform_default", None, True)
    assert w.upload(100).status_code == 409
    # everything but uploading keeps working
    assert w.client.get("/api/v1/documents").status_code == 200
    assert w.default(None).status_code == 200
    assert w.upload(100).status_code == 202

    assert len(w.audit("platform.setting")) == 2
    (latest, *_) = w.audit("platform.setting")
    assert (latest["target_type"], latest["target_id"]) == (
        "platform", str(uuid.UUID(int=0)))
    assert latest["before_json"]["default_limit_bytes"] == 5 * GIB
    assert latest["after_json"]["default_limit_bytes"] is None
    changes = w.audit("company.storage_limit")
    assert len(changes) == 3
    assert changes[-1]["before_json"] == {"mode": "default",
                                          "limit_bytes": None}
    assert changes[-1]["after_json"] == {"mode": "custom",
                                         "limit_bytes": 10 * GIB}


def test_warning_threshold_is_a_setting(w):                           # F-L
    w.default(GIB)
    w.holding(GIB * 85 // 100)
    r = w.client.patch(f"{API}/settings/storage",
                       json={"warn_percent": 90, "reason": WHY})
    assert r.status_code == 200
    assert r.json()["default_limit_bytes"] == GIB       # left alone
    mine = w.mine()
    assert (mine["warn_percent"], mine["percent"]) == (90, 85.0)


def test_bad_values_are_422_and_change_nothing(w):
    for body in ({"default_limit_bytes": 50 * MIB, "reason": WHY},
                 {"default_limit_bytes": 2 ** 63, "reason": WHY},
                 {"default_limit_bytes": "1000000000", "reason": WHY},
                 {"warn_percent": 49, "reason": WHY},
                 {"warn_percent": 100, "reason": WHY},
                 {"warn_percent": None, "reason": WHY},
                 {"warn_percent": 90, "reason": "no"},
                 {"warn_percent": 90},
                 {"reason": WHY}):
        r = w.client.patch(f"{API}/settings/storage", json=body)
        assert r.status_code == 422, (body, r.text)
    for body in ({"mode": "custom", "reason": WHY},
                 {"mode": "custom", "limit_bytes": 50 * MIB, "reason": WHY},
                 {"mode": "unlimited", "limit_bytes": GIB, "reason": WHY},
                 {"mode": "default", "limit_bytes": GIB, "reason": WHY},
                 {"mode": "huge", "reason": WHY},
                 {"mode": "unlimited"}):
        r = w.client.patch(f"{API}/companies/{w.c}/storage-limit", json=body)
        assert r.status_code == 422, (body, r.text)
    assert w.limit("unlimited", company=str(uuid.uuid4())).status_code == 404
    assert w.audit("platform.setting") == []
    assert w.audit("company.storage_limit") == []
    assert w.default(100 * MIB).status_code == 200      # the floor itself


def test_admin_storage_lists_orgs_and_companies(w):
    w.default(GIB)
    w.holding(256 * MIB, company=w.other)
    w.limit("custom", 512 * MIB, company=w.other)
    r = w.client.get(f"{API}/storage")
    assert r.status_code == 200, r.text
    assert (r.json()["total"], r.json()["page"]) == (1, 1)
    (org,) = r.json()["items"]
    assert (org["org_id"], org["used_bytes"], org["documents_stored"]) == (
        w.org, 256 * MIB, 1)
    rows = {c["company_id"]: c for c in org["companies"]}
    assert set(rows[w.other]) == {
        "company_id", "name", "retention_years", "used_bytes",
        "documents_stored", "limit_mode", "limit_bytes",
        "effective_limit_bytes", "limit_source", "percent"}
    assert (rows[w.other]["percent"], rows[w.other]["retention_years"],
            rows[w.other]["limit_bytes"]) == (50.0, 8, 512 * MIB)
    assert (rows[w.c]["used_bytes"], rows[w.c]["effective_limit_bytes"],
            rows[w.c]["limit_source"]) == (0, GIB, "platform_default")
    assert w.client.get(f"{API}/storage",
                        params={"org_id": w.org}).json()["total"] == 1
    assert w.client.get(f"{API}/storage", params={
        "org_id": str(uuid.uuid4())}).json()["items"] == []
    # originals removed by retention no longer count
    with committed(w.engine) as s:
        set_rls_context(s, uuid.UUID(w.org), uuid.UUID(w.other))
        s.execute(text("UPDATE documents SET original_deleted_at = now()"))
    (org,) = w.client.get(f"{API}/storage").json()["items"]
    assert (org["used_bytes"], org["documents_stored"]) == (0, 0)
