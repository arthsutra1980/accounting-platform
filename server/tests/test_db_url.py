"""normalize_database_url forces Postgres URLs onto the psycopg 3 driver, so a
bare `postgresql://` or a stray `+psycopg2` can't trigger a psycopg2 import
(we don't install psycopg2 — plan 0002 follow-up)."""
from __future__ import annotations

import pytest
from sqlalchemy.engine import make_url

from app.adapters.persistence.db import make_engine, normalize_database_url


@pytest.mark.parametrize("given", [
    "postgresql://u:p@h:5432/db",
    "postgresql+psycopg2://u:p@h:5432/db",
    "postgresql+psycopg://u:p@h:5432/db",
])
def test_postgres_urls_normalize_to_psycopg3(given):
    assert make_url(normalize_database_url(given)).drivername == "postgresql+psycopg"


def test_credentials_and_host_preserved():
    out = make_url(normalize_database_url("postgresql://user:secret@db.example:5432/app"))
    assert out.username == "user" and out.password == "secret"
    assert out.host == "db.example" and out.port == 5432 and out.database == "app"


def test_non_postgres_urls_untouched():
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_make_engine_uses_psycopg3_for_bare_postgres_url():
    # No connection is made at create_engine time, so this is safe offline; it
    # would raise ModuleNotFoundError at import if it resolved the psycopg2 dialect.
    engine = make_engine("postgresql://u:p@localhost:5432/db")
    assert engine.dialect.driver == "psycopg"
    engine.dispose()
