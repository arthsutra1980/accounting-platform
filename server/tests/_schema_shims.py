"""Shims for migration tests that seed rows through the ORM at an OLD schema.

The ORM models track the head schema, so a test that migrates to an older
revision and then creates a ``Company`` through the repositories needs the
columns later plans added. ``add_company_c1`` adds plan 0018 C1's
``companies.gst_filing_frequency`` (same default) and ``drop_company_c1`` takes
it away again before the test migrates past ``f2c8a4d6e1b9`` (whose upgrade adds
the real column, CHECK included)."""
from __future__ import annotations

from sqlalchemy import create_engine, text


def _run(engine_or_url, sql: str) -> None:
    engine = (create_engine(engine_or_url) if isinstance(engine_or_url, str)
              else engine_or_url)
    with engine.begin() as conn:
        conn.execute(text(sql))
    if isinstance(engine_or_url, str):
        engine.dispose()


def add_company_c1(engine_or_url) -> None:
    _run(engine_or_url,
         "ALTER TABLE companies ADD COLUMN IF NOT EXISTS gst_filing_frequency "
         "varchar(16) NOT NULL DEFAULT 'monthly'")


def drop_company_c1(engine_or_url) -> None:
    _run(engine_or_url,
         "ALTER TABLE companies DROP COLUMN IF EXISTS gst_filing_frequency")
