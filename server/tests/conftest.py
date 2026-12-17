"""Shared fixtures for the backend auth/persistence tests.

These tests need a **real Postgres** (RLS and the identity schema are Postgres
features; SQLite cannot stand in — that is the point of ADR-0013). Point
``TEST_DATABASE_URL`` at an empty throwaway database; the suite migrates it to
head (fresh schema + seeded roles) once per session, and isolates each test in a
rolled-back transaction.

    TEST_DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow_test pytest

If ``TEST_DATABASE_URL`` is unset, these tests skip (unit-only runs stay green).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.persistence.db import (make_engine, make_session_factory,
                                         set_rls_context)

_SERVER_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


def _migrate_to_head(url: str) -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(_SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.downgrade(cfg, "base")   # no-op on an empty DB
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def engine():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set — needs a real Postgres (ADR-0013)")
    eng = make_engine(TEST_DATABASE_URL)
    _migrate_to_head(TEST_DATABASE_URL)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine) -> Session:
    """A session in one transaction, rolled back after the test (isolation).

    Nothing a test does is committed, so tests never see each other's rows and
    the schema is untouched. RLS GUCs set with ``set_tenant`` are transaction-
    local and vanish on rollback too.
    """
    factory = make_session_factory(engine)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def set_tenant(db):
    """Set the RLS GUCs on the test's transaction (needed before touching
    tenant-data tables like ``documents``)."""
    def _set(org_id, company_id):
        set_rls_context(db, org_id, company_id)
    return _set


class _FakeExtractor:
    """Returns a fixed pre-classify purchase reading per file, so /extract can be
    exercised without the OCR/LLM stack. classify runs over it under the active
    company."""

    def extract(self, file_bytes, filename):
        from shared.models import Invoice, LineItem
        return [Invoice(
            source_file=filename, direction="purchase",
            party_gstin="07AAAAA0000A1Z5", party_name="Some Seller",
            invoice_number="INV-1", invoice_date="2026-04-10",
            items=[LineItem(description="Widget", quantity=1, unit="Nos",
                            rate=100.0, amount=100.0, gst_rate=18.0)],
            taxable_total=100.0)]


class _RecordingEmailSender:
    """Captures sent emails so tests can read the invite link/token."""

    def __init__(self):
        self.sent = []

    def send(self, *, to, subject, text, html=None):
        self.sent.append({"to": to, "subject": subject, "text": text,
                          "html": html})


class FakeIdentityProvider:
    """Stand-in IdentityProvider for integration tests: deterministic state +
    verifier, and a settable identity returned from ``exchange_code``."""

    def __init__(self):
        from app.ports.identity_provider import ExternalIdentity
        self.state = "test-state"
        self.code_verifier = "test-verifier"
        self.identity = ExternalIdentity(google_sub="google-new", email="new@x.com",
                                         name="New User", email_verified=True)

    def start_login(self):
        from app.ports.identity_provider import LoginChallenge
        return LoginChallenge(
            authorization_url=f"https://accounts.google.test/auth?state={self.state}",
            state=self.state, code_verifier=self.code_verifier)

    def exchange_code(self, *, code, code_verifier):
        return self.identity


@pytest.fixture()
def client(engine, monkeypatch, tmp_path):
    """A TestClient wired to the test Postgres + fakeredis + a fake IdP.

    Each request runs its own committing transaction (production ``get_db``
    semantics on the test engine), so data persists across requests within a
    test; data tables are truncated afterwards. Expose ``client.idp`` /
    ``client.store`` to drive the fake provider / inspect sessions.
    """
    import fakeredis
    from fastapi.testclient import TestClient

    from app.adapters.sessions.redis_session_store import RedisSessionStore

    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("SEED_DEFAULT_ORG", "false")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "blobs"))
    # a developer's .env / config.yaml must not send tests to R2 or a real queue
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("QUEUE", "inline")

    from app import deps
    deps.get_settings.cache_clear()
    deps.get_engine.cache_clear()
    deps.get_session_factory.cache_clear()
    deps.get_blob_storage.cache_clear()
    deps.get_task_queue.cache_clear()
    deps.get_job_registry.cache_clear()

    import app.main as main

    factory = make_session_factory(engine)

    def _override_db():
        yield from deps.transactional_session(factory)

    store = RedisSessionStore(
        fakeredis.FakeStrictRedis(decode_responses=True), ttl_seconds=3600)
    idp = FakeIdentityProvider()
    emails = _RecordingEmailSender()

    main.app.dependency_overrides[deps.get_db] = _override_db
    main.app.dependency_overrides[deps.get_session_store] = lambda: store
    main.app.dependency_overrides[deps.get_identity_provider] = lambda: idp
    main.app.dependency_overrides[deps.get_email_sender] = lambda: emails
    main.app.dependency_overrides[deps.get_extractor] = lambda: _FakeExtractor()
    # Plan 0010 K3: a new company's first FY defaults to the Indian FY of
    # "today" — pin the clock so API tests always get FY 2026-27.
    import datetime as _dt
    from app.services import company_setup
    monkeypatch.setattr(company_setup, "today", lambda: _dt.date(2026, 12, 1))
    # jobs run outside FastAPI's injection: hand them the same override
    monkeypatch.setattr(
        deps, "get_job_extractor",
        lambda: main.app.dependency_overrides.get(deps.get_extractor,
                                                  deps.get_extractor)())

    # the truncation below cascades from users into the seeded settings row:
    # every client test starts from what the migration seeds
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO platform_settings (key, value) VALUES ('storage', "
            "'{\"default_limit_bytes\": null, \"warn_percent\": 80}') "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, "
            "updated_at = now(), updated_by = NULL"))

    with TestClient(main.app, follow_redirects=False) as c:
        c.idp = idp
        c.store = store
        c.emails = emails.sent
        c.app = main.app          # for building extra clients (multi-user tests)
        c.blob_root = tmp_path / "blobs"
        yield c

    deps.get_blob_storage.cache_clear()

    main.app.dependency_overrides.clear()
    with engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE documents, memberships, user_invitations, companies, "
            "users, organizations RESTART IDENTITY CASCADE"))


def after_extraction(client, response):
    """The entries of an accepted upload as they stand once the inline queue has
    run its jobs: each one's status and reading, re-read from the API."""
    assert response.status_code == 202, response.text
    entries = []
    for entry in response.json()["documents"]:
        detail = client.get(f"/api/v1/documents/{entry['id']}").json()
        reading = detail["extraction"] or {}
        entries.append({**entry, "status": detail["status"],
                        "invoices": reading.get("invoices", [])})
    return entries


@pytest.fixture()
def seed_org_company(db):
    """Create an org + company directly (identity plane, no RLS) and return
    their ids, for tests that need a tenant to hang data off."""
    from app.adapters.persistence import models as m
    org = m.Organization(name="Test Org", org_type="ca_firm")
    db.add(org)
    db.flush()
    company = m.Company(org_id=org.id, name="Test Co", gstin="",
                        state_code="27")
    db.add(company)
    db.flush()
    return org.id, company.id
