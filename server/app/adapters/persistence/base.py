"""Declarative base + shared metadata for the SQLAlchemy ORM (ADR-0013).

ORM models are an *adapter-layer* concern and live under
``app.adapters.persistence`` — the domain stays ORM-free (P3). Everything that
maps to a table inherits from ``Base`` so a single ``Base.metadata`` describes
the whole schema for Alembic.

The naming convention gives every index/constraint a deterministic name, which
is what lets Alembic autogenerate and, crucially, downgrade them by name.
"""
from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Deterministic constraint/index names (Alembic needs these to drop by name).
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for all ORM models; owns the schema's ``MetaData``."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
