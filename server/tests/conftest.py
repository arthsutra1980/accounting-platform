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
