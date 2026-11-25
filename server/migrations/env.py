"""Alembic migration environment for the LedgerFlow server (ADR-0013).

Resolves the monorepo import roots (same scheme as conftest.py / pyproject's
pytest pythonpath), imports the ORM metadata, and resolves the database URL from
the environment so no secret or host is stored in alembic.ini (P2).

URL precedence: an explicit ``sqlalchemy.url`` set programmatically (the test
harness sets it to a throwaway database) → ``DATABASE_URL`` env → the Settings
default. This keeps `alembic upgrade head` working in dev, in Docker, and under
the test fixtures without special-casing.
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# --- monorepo import roots (repo root -> `shared`, server -> `app`) ----------
_SERVER_DIR = Path(__file__).resolve().parents[1]          # .../server
_REPO_ROOT = _SERVER_DIR.parent                            # repo root
for _p in (_REPO_ROOT, _SERVER_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.adapters.persistence.base import Base  # noqa: E402

# Import the models so their tables register on Base.metadata for autogenerate.
# Guarded so the environment still works before any model module exists (B0.4
# lands before B1); once models exist this import is a no-op cost.
try:
    import app.adapters.persistence.models  # noqa: F401,E402
except ImportError:
    pass

from app.settings import Settings  # noqa: E402

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    return (config.get_main_option("sqlalchemy.url")
            or os.getenv("DATABASE_URL")
            or Settings().database_url)


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(
        section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
