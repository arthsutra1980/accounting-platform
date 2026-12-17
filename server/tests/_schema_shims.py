"""Shims for migration tests that seed rows through the ORM at an OLD schema.

The ORM models track the head schema, so a test that migrates to an older
revision and then creates a ``Company`` through the repositories needs the
columns later plans added. ``add_company_c1`` adds plan 0018 C1's
``companies.gst_filing_frequency`` (same default) and ``drop_company_c1`` takes
it away again before the test migrates past ``f2c8a4d6e1b9`` (whose upgrade adds
the real column, CHECK included).

Plan 0018 E adds more columns the ORM reads on rows a migration test seeds
(``parties.reverse_charge_default``, ``vouchers.reverse_charge``, the
``cess_rate`` columns); the same two
helpers add and drop them too."""
from __future__ import annotations

from sqlalchemy import create_engine, text


def _run(engine_or_url, sql: str) -> None:
    engine = (create_engine(engine_or_url) if isinstance(engine_or_url, str)
              else engine_or_url)
    with engine.begin() as conn:
        conn.execute(text(sql))
    if isinstance(engine_or_url, str):
        engine.dispose()


# (table, column, type) added by later plans that the head ORM reads
_LATER_COLUMNS = (
    # plan 0023 BE-A1 (f4b8d2a6c9e3): platform admin + suspension
    ("users", "is_platform_admin", "boolean NOT NULL DEFAULT false"),
    ("users", "suspended_at", "timestamptz"),
    ("users", "suspended_by", "uuid"),
    ("users", "suspension_reason", "text"),
    ("organizations", "status", "varchar(16) NOT NULL DEFAULT 'active'"),
    ("organizations", "suspended_at", "timestamptz"),
    ("organizations", "suspended_by", "uuid"),
    ("organizations", "suspension_reason", "text"),
    ("parties", "reverse_charge_default", "boolean NOT NULL DEFAULT false"),
    ("vouchers", "reverse_charge", "boolean NOT NULL DEFAULT false"),
    ("stock_items", "cess_rate", "numeric(9,4)"),
    ("stock_groups", "cess_rate", "numeric(9,4)"),
    ("voucher_item_lines", "cess_rate", "numeric(9,4)"),
    # plan 0021 BE1 (e5a9c3d7b1f2): retention of stored originals
    ("organizations", "document_retention_years",
     "smallint NOT NULL DEFAULT 8"),
    ("companies", "document_retention_years", "smallint"),
    ("documents", "retain_until", "date"),
    ("documents", "retention_class", "varchar(8)"),
    ("documents", "original_deleted_at", "timestamptz"),
    # plan 0023 BE-B2 (a7c3e9f1b5d2): storage limits
    ("companies", "storage_limit_mode", "varchar(16) NOT NULL DEFAULT 'default'"),
    ("companies", "storage_limit_bytes", "bigint"),
)


def add_company_c1(engine_or_url) -> None:
    _run(engine_or_url,
         "ALTER TABLE companies ADD COLUMN IF NOT EXISTS gst_filing_frequency "
         "varchar(16) NOT NULL DEFAULT 'monthly'")
    for table, col, typ in _LATER_COLUMNS:
        _run(engine_or_url, f"DO $$ BEGIN IF to_regclass('{table}') IS NOT "
             f"NULL THEN ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} "
             f"{typ}; END IF; END $$")


def drop_company_c1(engine_or_url) -> None:
    _run(engine_or_url,
         "ALTER TABLE companies DROP COLUMN IF EXISTS gst_filing_frequency")
    for table, col, _typ in _LATER_COLUMNS:
        _run(engine_or_url, f"DO $$ BEGIN IF to_regclass('{table}') IS NOT "
             f"NULL THEN ALTER TABLE {table} DROP COLUMN IF EXISTS {col}; "
             f"END IF; END $$")
