"""Data contracts exchanged across the persistence ports (ORM-free).

The repository ports (``UserRepo``, ``OrgRepo``, …) speak in these frozen
dataclasses, never in SQLAlchemy ORM objects — that is what keeps the domain /
service layer free of the ORM (P3, ADR-0013). The SQLAlchemy adapters
(``app.adapters.persistence``) translate their ORM rows to and from these DTOs.

They are plain read models: immutable snapshots a handler can serialise or make
decisions on. Writes go through the port methods, not by mutating a DTO.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


@dataclass(frozen=True)
class Org:
    id: uuid.UUID
    name: str
    org_type: str
    pan: Optional[str]
    address: Optional[str]
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class Company:
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    gstin: str
    state_code: str
    pan: str
    registration_type: str
    address: str
    pincode: str
    stock_enabled: bool
    fy_start: Optional[date]
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class User:
    id: uuid.UUID
    email: str
    google_sub: Optional[str]
    name: Optional[str]
    status: str


@dataclass(frozen=True)
class Membership:
    id: uuid.UUID
    user_id: uuid.UUID
    org_id: uuid.UUID
    company_id: Optional[uuid.UUID]
    role: str
    status: str


@dataclass(frozen=True)
class Invitation:
    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    grants: list
    token_hash: str
    status: str
    expires_at: datetime
    invited_by: Optional[uuid.UUID]


@dataclass(frozen=True)
class Document:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    filename: str
    storage_ref: Optional[str]
    kind: str
    extraction_json: Optional[dict]
    status: str
    created_by: Optional[uuid.UUID]
    created_at: Optional[datetime] = None
