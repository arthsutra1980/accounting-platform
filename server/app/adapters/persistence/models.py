"""SQLAlchemy ORM models — the identity plane + the first tenant-data table.

These are **adapter-layer** objects (ADR-0013, P3): the domain never imports
them. They map the entities decided in ADR-0016/0017/0018:

**Identity plane** (app-enforced, ADR-0018) — ``organizations``, ``companies``,
``users``, ``roles``, ``memberships``, ``user_invitations``. A person is one
global ``users`` row (one per Google ``sub``); an Organization owns 1..N
Companies; a ``memberships`` row grants a (role) to a user over an org
(``company_id IS NULL`` = org-scoped admin) or a specific company.

**Tenant-data plane** (Postgres RLS, ADR-0018) — ``documents``. Every row carries
``org_id`` + ``company_id``; RLS policies (added in the B1.5 migration) scope
reads/writes to the session's active org + company.

Money/quantity note (B1.3, ADR-0013): none of these tables hold monetary or
quantity values, so there are no ``Numeric``/``Float`` columns here. When the
accounting engine (Module 6) adds money columns they MUST be ``Numeric`` mapped
to Python ``Decimal`` — never ``Float``.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Optional

from decimal import Decimal

from sqlalchemy import (CHAR, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
                        ForeignKeyConstraint,
                        Index, Integer, Numeric, SmallInteger, String, Text,
                        UniqueConstraint, func, select, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from .base import Base


def _uuid_pk() -> Mapped[uuid.UUID]:
    """A UUID primary key, defaulted both client-side (so a new object has an id
    before flush) and server-side (``gen_random_uuid()``, built into PG13+)."""
    return mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
        server_default=text("gen_random_uuid()"))


class TimestampMixin:
    """created_at / updated_at, both DB-managed (UTC)."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
        onupdate=func.now())


# ---------------------------------------------------------------------------
# Identity plane
# ---------------------------------------------------------------------------
class Organization(TimestampMixin, Base):
    """A tenant root. Independent business = one company; CA firm = many."""

    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("document_retention_years IN (8, 10, 12)",
                        name="document_retention_years"),
        CheckConstraint("status IN ('active', 'suspended')", name="status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # business | ca_firm — for UX only (ADR-0017); does not fork any logic.
    org_type: Mapped[str] = mapped_column(String(32), nullable=False,
                                          server_default=text("'business'"))
    pan: Mapped[Optional[str]] = mapped_column(String(10))       # firm PAN, optional
    address: Mapped[Optional[str]] = mapped_column(Text)
    # Default retention of stored originals (years after FY end), plan 0021:
    # 8 | 10 | 12. A company's own value, when set, wins.
    document_retention_years: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("8"))
    # active | suspended (plan 0023)
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                       server_default=text("'active'"))
    # Platform suspension (plan 0023 AC1): when, by which admin, and why.
    suspended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True))
    suspended_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    suspension_reason: Mapped[Optional[str]] = mapped_column(Text)

    companies: Mapped[list["Company"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan")
    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan")
    invitations: Mapped[list["UserInvitation"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan")


class Company(TimestampMixin, Base):
    """A set of books under an org. Subsumes Phase-0's ``clients`` row.

    The identity fields mirror the old ``CompanyConfig`` so the existing single
    client ports in one-to-one (B1.8). ``fy_start`` is the company's financial
    year start date (minimal onboarding field, ADR-0017).
    """

    __tablename__ = "companies"
    __table_args__ = (
        # One GSTIN per org (re-adding a company the org already has is a
        # mistake, not a new company). Partial so half-entered rows (no GSTIN
        # yet) don't collide — mirrors the Phase-0 clients.gstin index.
        Index("uq_companies_org_gstin", "org_id", "gstin", unique=True,
              postgresql_where=text("gstin <> ''")),
        CheckConstraint("gst_filing_frequency IN ('monthly', 'quarterly')",
                        name="gst_filing_frequency"),
        CheckConstraint("document_retention_years IS NULL OR "
                        "document_retention_years IN (8, 10, 12)",
                        name="document_retention_years"),
        # per-company storage limit, plan 0023 AC8
        CheckConstraint(
            "storage_limit_mode IN ('default', 'custom', 'unlimited')",
            name="storage_limit_mode"),
        CheckConstraint(
            "(storage_limit_mode = 'custom') = "
            "(storage_limit_bytes IS NOT NULL)", name="storage_limit_bytes"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    gstin: Mapped[str] = mapped_column(String(15), nullable=False,
                                      server_default=text("''"))
    state_code: Mapped[str] = mapped_column(String(2), nullable=False,
                                            server_default=text("''"))
    pan: Mapped[str] = mapped_column(String(10), nullable=False,
                                    server_default=text("''"))
    registration_type: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'Regular'"))
    address: Mapped[str] = mapped_column(Text, nullable=False,
                                        server_default=text("''"))
    pincode: Mapped[str] = mapped_column(String(6), nullable=False,
                                        server_default=text("''"))
    stock_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"))
    # only a platform admin changes these (services.storage_quota)
    storage_limit_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'default'"))
    storage_limit_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    fy_start: Mapped[Optional[date]] = mapped_column(Date)
    # GST return periods offered: monthly | quarterly (QRMP) — plan 0018 C1.
    gst_filing_frequency: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'monthly'"))
    # Retention of stored originals, plan 0021: 8 | 10 | 12; NULL = follow the
    # organization's default.
    document_retention_years: Mapped[Optional[int]] = mapped_column(
        SmallInteger)

    organization: Mapped["Organization"] = relationship(back_populates="companies")
    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="company", cascade="all, delete-orphan")
    documents: Mapped[list["Document"]] = relationship(back_populates="company")


class User(TimestampMixin, Base):
    """A global person (ADR-0017). One row per Google ``sub``; a person may hold
    memberships across many orgs.

    ``google_sub`` is NULL for an ``invited`` user who has not yet signed in; it
    is bound on first Google sign-in (matched to the invite email). ``email`` is
    the verified Google email, stored lowercased and unique — invites match on it.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    google_sub: Mapped[Optional[str]] = mapped_column(String(255), unique=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    name: Mapped[Optional[str]] = mapped_column(String(255))
    # invited | active | suspended | disabled (disabled == suspended, plan 0023)
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                       server_default=text("'invited'"))
    # LedgerFlow team member; granted only by ``app.admin_cli`` (ADR-0046).
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))
    # Platform suspension (plan 0023 AC1): when, by which admin, and why.
    suspended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True))
    suspended_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    suspension_reason: Mapped[Optional[str]] = mapped_column(Text)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user", cascade="all, delete-orphan")


class Role(Base):
    """Catalogue of RBAC roles (SRS §3). Permission *sets* are mapped in code
    (``app.services.authz``); this table is the referential catalogue a
    membership's ``role`` points at. ``scope`` records whether the role is held
    at platform / org / company level."""

    __tablename__ = "roles"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform|org|company
    description: Mapped[Optional[str]] = mapped_column(Text)


class Membership(TimestampMixin, Base):
    """(user × org × company? × role) — the unit of access (ADR-0016/0017).

    ``company_id IS NULL`` ⇒ an org-scoped role (Org/CA-Firm Admin over all
    companies in the org). A set company ⇒ a per-company role. ``status`` is
    ``invited`` until the user accepts, ``active`` once bound, ``revoked`` on
    soft-deactivation (records retained; session killed — ADR-0017).
    """

    __tablename__ = "memberships"
    __table_args__ = (
        # At most one membership per (user, org, company?, role). NULLS NOT
        # DISTINCT so two org-scoped rows (company_id IS NULL) with the same
        # role also collide (PG15+ / PG18).
        Index("uq_memberships_identity", "user_id", "org_id", "company_id",
              "role", unique=True, postgresql_nulls_not_distinct=True),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True)
    org_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True)
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
        index=True)
    role: Mapped[str] = mapped_column(
        String(32), ForeignKey("roles.key"), nullable=False)
    # invited | active | revoked
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                       server_default=text("'invited'"))

    user: Mapped["User"] = relationship(back_populates="memberships")
    organization: Mapped["Organization"] = relationship(back_populates="memberships")
    company: Mapped[Optional["Company"]] = relationship(back_populates="memberships")


class UserInvitation(TimestampMixin, Base):
    """A pending worker invite (ADR-0017). The single-use token is never stored;
    only its SHA-256 hash (``token_hash``). ``grants`` is the intended set of
    (company_id, role) pairs the matching memberships were created for.
    """

    __tablename__ = "user_invitations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    # [{"company_id": "<uuid>|null", "role": "accountant"}, ...]
    grants: Mapped[list] = mapped_column(JSONB, nullable=False,
                                        server_default=text("'[]'::jsonb"))
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # pending | accepted | expired | revoked
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                       server_default=text("'pending'"))
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    invited_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    organization: Mapped["Organization"] = relationship(back_populates="invitations")


class PlatformSetting(Base):
    """A platform-wide setting edited by a platform admin (plan 0023 AC8).
    Identity plane, no RLS."""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))


class PlatformAuditLog(Base):
    """One platform-admin action (plan 0023 AC1). Identity plane: no RLS, since
    an action on a user or an org belongs to no company. Append-only — the repo
    exposes ``record`` and ``list`` only. ``target_id`` carries no FK (it is
    polymorphic, and the log outlives its target)."""

    __tablename__ = "platform_audit_logs"
    __table_args__ = (
        Index("ix_platform_audit_logs_target", "target_type", "target_id",
              text("created_at DESC")),
        Index("ix_platform_audit_logs_created_at", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    actor_label: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                                 nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    before_json: Mapped[Optional[dict]] = mapped_column(JSONB)
    after_json: Mapped[Optional[dict]] = mapped_column(JSONB)


# ---------------------------------------------------------------------------
# Tenant-data plane (RLS — policies added in the B1.5 migration)
# ---------------------------------------------------------------------------
class Document(TimestampMixin, Base):
    """An uploaded document + its extraction result, scoped to one company.

    The first tenant-data table (ADR-0018) and the seed for Module 3. ``org_id``
    + ``company_id`` carry the tenant; RLS filters every query to the active
    company. ``extraction_json`` holds the pipeline's result verbatim (the
    pipeline itself is unchanged, P5). ``storage_ref`` is the ``scheme:key`` of
    the retained original (ADR-0022).
    """

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("byte_size >= 0", name="byte_size_nonneg"),
        CheckConstraint(
            "status IN ('uploaded', 'queued', 'processing', 'extracted', "
            "'reviewed', 'partially_bridged', 'bridged', 'failed', "
            "'rejected_duplicate')",
            name="status_valid"),
        # duplicate-upload lookup (D1.3.1). Not unique: failed uploads may
        # repeat, and rows from before D1.3 may already hold the same bytes.
        Index("ix_documents_company_content_sha256", "company_id",
              "content_sha256"),
        # same-invoice lookup (plan 0008). Not unique: rejected duplicates
        # carry the same identity as the document they repeat.
        Index("ix_documents_company_invoice_identity", "company_id",
              "party_gstin", "invoice_number"),
        CheckConstraint("retention_class IN ('books', 'short')",
                        name="retention_class_valid"),
        # the nightly cleanup's due-list (plan 0021)
        Index("ix_documents_retention_due", "retain_until",
              postgresql_where=text("storage_ref IS NOT NULL AND "
                                    "original_deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_ref: Mapped[Optional[str]] = mapped_column(String(1024))
    # Integrity facts about the stored original (ADR-0022); NULL on rows that
    # predate byte retention. content_type is sniffed from the bytes.
    content_sha256: Mapped[Optional[str]] = mapped_column(CHAR(64))
    byte_size: Mapped[Optional[int]] = mapped_column(BigInteger)
    content_type: Mapped[Optional[str]] = mapped_column(String(128))
    # invoice | gstr2a | ...
    kind: Mapped[str] = mapped_column(String(32), nullable=False,
                                     server_default=text("'invoice'"))
    extraction_json: Mapped[Optional[dict]] = mapped_column(JSONB)
    # Which invoice this is, for duplicate detection: written by the extraction
    # job in normalised form (app.domain.reconcile.invoice_key), so not for
    # display. NULL unless the reading holds exactly one invoice with both.
    party_gstin: Mapped[Optional[str]] = mapped_column(String(64))
    invoice_number: Mapped[Optional[str]] = mapped_column(String(64))
    # app.domain.document_status
    status: Mapped[str] = mapped_column(String(32), nullable=False,
                                       server_default=text("'uploaded'"))
    # Soft delete (ADR-0022): set = hidden from the inbox and from both
    # duplicate lookups. The row and the stored original are kept.
    discarded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True))
    # Times an extraction job has claimed this document (its retry budget).
    extraction_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    # Retention of the stored original (plan 0021, ADR-0043). ``retain_until``
    # + ``retention_class`` are an index stamped by hooks and the nightly job
    # (NULL = hold, never deleted); the delete pass re-derives them before it
    # deletes. ``original_deleted_at`` is set when the object was removed.
    retain_until: Mapped[Optional[date]] = mapped_column(Date)
    retention_class: Mapped[Optional[str]] = mapped_column(String(8))
    original_deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True))

    company: Mapped["Company"] = relationship(back_populates="documents")


# ---------------------------------------------------------------------------
# Accounting engine — masters-lite (Module 6, Phase C0). Tenant-data plane:
# every table carries org_id + company_id and is under RLS (policies in the C0
# migration). Money has not entered yet — none of these tables hold monetary
# values, so there are no Numeric columns here (ADR-0021). Natures/codes/specs
# are defined ORM-free in app.domain.coa; these are just their tables.
# ---------------------------------------------------------------------------
class _TenantColumns:
    """Mixin: the two tenant-scoping columns every engine table carries (the RLS
    key, ADR-0013/0016). Declared as plain attributes so each concrete table
    gets its own FK/index with the naming convention applied."""

    @staticmethod
    def org_fk() -> Mapped[uuid.UUID]:
        return mapped_column(
            PGUUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False, index=True)

    @staticmethod
    def company_fk() -> Mapped[uuid.UUID]:
        return mapped_column(
            PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False, index=True)


class FinancialYear(TimestampMixin, Base):
    """A company's financial year (e.g. 2026-27). Periods (C3) and voucher number
    series (C2) hang off it. ``status`` is ``open | closed | locked``."""

    __tablename__ = "financial_years"
    __table_args__ = (
        UniqueConstraint("company_id", "label", name="uq_financial_years_company_label"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    label: Mapped[str] = mapped_column(String(16), nullable=False)
    # open | closed | locked
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        server_default=text("'open'"))


class FinancialPeriod(TimestampMixin, Base):
    """A monthly period of a financial year (ADR-0025 #6, Phase C3). The FY is
    divided into 12 periods (``month`` = 1..12 from the FY start); a posting's
    date maps to its period and a posting into a ``locked`` period is refused
    unless an authorised role unlocks it. FY close locks all 12.

    Carries ``org_id`` + ``company_id`` for the uniform tenant RLS policy (every
    engine table does — ADR-0013/0016). One period per (fy, month)."""

    __tablename__ = "financial_periods"
    __table_args__ = (
        UniqueConstraint("fy_id", "month", name="uq_financial_periods_fy_month"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    fy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("financial_years.id", ondelete="CASCADE"),
        nullable=False, index=True)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    # open | locked
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        server_default=text("'open'"))
    locked_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    locked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True))


class AccountGroup(TimestampMixin, Base):
    """A node in the chart-of-accounts tree (self-referential). ``nature`` is one
    of asset|liability|income|expense|equity (the five of ADR-0020). Group names
    are unique within a company."""

    __tablename__ = "account_groups"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_account_groups_company_name"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("account_groups.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    nature: Mapped[str] = mapped_column(String(16), nullable=False)
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))


class Party(TimestampMixin, Base):
    """A customer/supplier **identity** (ADR-0025 addendum). Separate from its
    accounting ledger: the balance lives on the ledger (``ledgers.party_id`` →
    this row), the identity lives here. Party names are unique within a company
    case-insensitively, and a GSTIN (stored normalised) names at most one party
    per company (plan 0011 BE2)."""

    __tablename__ = "parties"
    __table_args__ = (
        Index("uq_parties_company_lower_name", "company_id", text("lower(name)"),
              unique=True),
        Index("uq_parties_company_gstin", "company_id", "gstin", unique=True,
              postgresql_where=text("gstin IS NOT NULL AND gstin <> ''")),
        # Target of composite FKs from company-scoped children (plan 0012b).
        UniqueConstraint("company_id", "id", name="uq_parties_company_id_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # customer | supplier | both
    party_type: Mapped[str] = mapped_column(String(16), nullable=False,
                                            server_default=text("'both'"))
    gstin: Mapped[Optional[str]] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2), nullable=False,
                                            server_default=text("''"))
    pan: Mapped[Optional[str]] = mapped_column(String(10))
    address: Mapped[Optional[str]] = mapped_column(Text)
    pincode: Mapped[Optional[str]] = mapped_column(String(6))
    # Regular | Composition | Unregistered/Consumer
    registration_type: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'Regular'"))
    # "purchases from this supplier are usually under reverse charge" — pre-ticks
    # a purchase's reverse_charge flag (plan 0018 E-C1).
    reverse_charge_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))


class Ledger(TimestampMixin, Base):
    """A posting account under an account group. Vouchers/entries Dr/Cr against
    ledgers. ``party_id`` (nullable, UNIQUE) links a per-party AR/AP sub-ledger
    to its ``parties`` identity row — a party has at most one control ledger.
    ``code`` is set (and unique) only for system ledgers (stable resolution key);
    user ledgers leave it NULL. Ledger names are unique within a company,
    case-insensitively (plan 0011 BE2)."""

    __tablename__ = "ledgers"
    __table_args__ = (
        Index("uq_ledgers_company_lower_name", "company_id", text("lower(name)"),
              unique=True),
        # Stable system code is unique per company when present (partial).
        Index("uq_ledgers_company_code", "company_id", "code", unique=True,
              postgresql_where=text("code IS NOT NULL")),
        # A party has at most one control ledger (ERD: PARTIES ||--o| LEDGERS).
        Index("uq_ledgers_party_id", "party_id", unique=True,
              postgresql_where=text("party_id IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    account_group_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("account_groups.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    party_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("parties.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(32))
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))


class VoucherType(TimestampMixin, Base):
    """A class of voucher (Sales/Purchase/Payment/…). Carries the numbering
    config (prefix + width); the live counter lives per FY in
    ``voucher_number_sequences``. Type codes are unique within a company."""

    __tablename__ = "voucher_types"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_voucher_types_company_code"),
        UniqueConstraint("company_id", "name", name="uq_voucher_types_company_name"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    # sales|purchase|payment|receipt|journal|contra|opening_balance|credit_note|debit_note
    nature: Mapped[str] = mapped_column(String(24), nullable=False)
    number_prefix: Mapped[str] = mapped_column(String(8), nullable=False,
                                               server_default=text("''"))
    number_width: Mapped[int] = mapped_column(Integer, nullable=False,
                                              server_default=text("4"))
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))


class VoucherNumberSequence(Base):
    """The gapless per-(company × voucher_type × FY) counter (ADR-0025 #3). The
    row is ``SELECT … FOR UPDATE``'d at POST (C2), incremented, and the number
    formatted from ``prefix`` + zero-padded ``last_number`` to ``width``. Created
    here (schema) in C0; the posting service drives it in C2."""

    __tablename__ = "voucher_number_sequences"
    __table_args__ = (
        UniqueConstraint("company_id", "voucher_type_id", "fy_id",
                         name="uq_voucher_number_sequences_series"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    voucher_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("voucher_types.id", ondelete="CASCADE"),
        nullable=False, index=True)
    fy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("financial_years.id", ondelete="CASCADE"),
        nullable=False, index=True)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False,
                                             server_default=text("0"))
    prefix: Mapped[str] = mapped_column(String(8), nullable=False,
                                        server_default=text("''"))
    width: Mapped[int] = mapped_column(Integer, nullable=False,
                                       server_default=text("4"))


# ---------------------------------------------------------------------------
# Accounting engine — vouchers + draft lines (Module 6, Phase C1). The two-tier
# ledger's FIRST tier (ADR-0020): a voucher is captured/edited as mutable draft
# ``voucher_lines``; the immutable ``ledger_entries`` tier (C2) is written only
# at POST. A draft touches no ledger. Money enters here — ``debit``/``credit``
# are ``NUMERIC(18,2)`` ↔ Python ``Decimal`` (ADR-0021), never float.
# ---------------------------------------------------------------------------
class Voucher(TimestampMixin, Base):
    """A voucher header (ADR-0020 §6). Created as a ``draft`` with mutable
    ``voucher_lines`` and NO ledger impact; ``number`` is NULL until POST (C2),
    which stamps ``posted_by``/``posted_at`` and writes the immutable journal.

    Corrections never edit a posted voucher — the self-referential links record a
    cancellation (same-dated contra, original → ``cancelled``,
    ``cancelled_by_voucher_id``) or a reversal (new dated voucher;
    ``reverses_voucher_id`` on the reversal, ``reversal_voucher_id`` on the
    original, which stays ``posted``) — ADR-0025 #5. Those flows are built in C3;
    the columns are the seam.

    ``source`` + ``source_document_id`` + ``source_item_key`` carry the
    idempotency unit for the extraction→draft bridge (ADR-0025 #4): a UNIQUE
    ``(company_id, source, source_document_id, source_item_key,
    voucher_type_id)`` stops a replayed pipeline spawning duplicate drafts, while
    several invoices of one document stay distinct. ``source_document_id`` is NULL for manual
    vouchers, so (NULLs distinct) manual entry is never deduped — only an
    extraction tied to a real document is.
    """

    __tablename__ = "vouchers"
    __table_args__ = (
        UniqueConstraint("company_id", "source", "source_document_id",
                         "source_item_key", "voucher_type_id",
                         name="uq_vouchers_source_document"),
        CheckConstraint(
            "(source = 'extraction') = (source_item_key IS NOT NULL)",
            name="source_item_key_matches_source"),
        CheckConstraint("source_item_key >= 0",
                        name="source_item_key_nonneg"),
        # At most one reversal voucher per original (ADR-0025 #5).
        Index("uq_vouchers_reverses_voucher_id", "reverses_voucher_id",
              unique=True,
              postgresql_where=text("reverses_voucher_id IS NOT NULL")),
        # Duplicate-invoice lookups + reconciliation (plan 0018 A, ADR-0039).
        Index("ix_vouchers_company_party_gstin_invoice", "company_id",
              "party_gstin", "party_invoice_no"),
        CheckConstraint(
            "gst_detail_status IS NULL OR gst_detail_status IN "
            "('complete', 'incomplete')", name="gst_detail_status"),
        CheckConstraint(
            "note_reason IS NULL OR note_reason IN "
            "('return', 'price_change', 'other')", name="note_reason"),
        Index("ix_vouchers_against_voucher_id", "against_voucher_id",
              postgresql_where=text("against_voucher_id IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    fy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("financial_years.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    voucher_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("voucher_types.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    # NULL until POST — abandoned drafts must not burn a gapless number (ADR-0025 #3).
    number: Mapped[Optional[str]] = mapped_column(String(32))
    date: Mapped[date] = mapped_column(Date, nullable=False)
    # draft | posted | cancelled | reversed
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        server_default=text("'draft'"))
    narration: Mapped[Optional[str]] = mapped_column(Text)
    # manual | extraction
    source: Mapped[str] = mapped_column(String(16), nullable=False,
                                        server_default=text("'manual'"))
    source_document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"))
    # Which invoice of the source document: its position in extraction_json.
    # Set exactly when source='extraction'.
    source_item_key: Mapped[Optional[int]] = mapped_column(Integer)
    cancelled_by_voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"))
    reverses_voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"))
    reversal_voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="SET NULL"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    posted_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # GST identity snapshot (plan 0018 A, ADR-0039); NULL on non-GST vouchers.
    # purchase: the supplier's invoice no./date; sales: our `number` is the
    # invoice no., `external_invoice_no` an optional one from another system.
    party_invoice_no: Mapped[Optional[str]] = mapped_column(String(32))
    party_invoice_date: Mapped[Optional[date]] = mapped_column(Date)
    external_invoice_no: Mapped[Optional[str]] = mapped_column(String(32))
    place_of_supply: Mapped[Optional[str]] = mapped_column(String(2))
    party_gstin: Mapped[Optional[str]] = mapped_column(String(15))
    # complete | incomplete (NULL for non-GST types)
    gst_detail_status: Mapped[Optional[str]] = mapped_column(String(12))
    # Credit / debit notes (plan 0018 B, ADR-0039): the invoice a note is
    # against (NULL for a note without a single original, then the typed
    # ``original_invoice_no`` / ``original_invoice_date``) and why it was issued.
    against_voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="RESTRICT"))
    original_invoice_no: Mapped[Optional[str]] = mapped_column(String(32))
    original_invoice_date: Mapped[Optional[date]] = mapped_column(Date)
    # return | price_change | other (NULL on non-note vouchers)
    note_reason: Mapped[Optional[str]] = mapped_column(String(16))
    # Inward reverse charge (plan 0018 E-C1): frozen once posted (trigger
    # ``trg_vouchers_reverse_charge_frozen``).
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))

    lines: Mapped[list["VoucherLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan",
        order_by="VoucherLine.line_no")
    # The invoice a credit/debit note is against (read-only convenience).
    against_voucher: Mapped[Optional["Voucher"]] = relationship(
        "Voucher", remote_side="Voucher.id", foreign_keys="[Voucher.against_voucher_id]",
        viewonly=True, lazy="select")
    # The voucher type (its ``nature`` drives which invoice no. a voucher shows).
    voucher_type: Mapped["VoucherType"] = relationship(
        viewonly=True, lazy="joined", innerjoin=True)
    # Per (rate, HSN) tax detail (plan 0018 A).
    gst_lines: Mapped[list["VoucherGstLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan",
        order_by="VoucherGstLine.line_no", lazy="selectin")
    # Stock item lines (plan 0012) — loaded with the voucher in one batched
    # SELECT … IN (selectin), so listing vouchers stays one query per table.
    items: Mapped[list["VoucherItemLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan",
        order_by="VoucherItemLine.line_no", lazy="selectin")


class VoucherLine(Base):
    """One Dr/Cr line of a voucher's draft (ADR-0020 §1/§3). Mutable only while
    the parent voucher is ``draft``; deleting the voucher cascades its lines.

    ``debit`` / ``credit`` are ``NUMERIC(18,2)`` (↔ ``Decimal``, ADR-0021);
    **exactly one is non-zero** per line (the ``ck_voucher_lines_dr_xor_cr`` CHECK,
    ADR-0020 §3). Tax is modelled as its own lines against the tax-head ledgers,
    not as columns — so a line is purely an amount against one ledger. ``bill_ref``
    /``bill_type`` (ADR-0025 #7) and ``cost_centre_id`` (ADR-0025 #8) are captured
    seams; their engines are deferred. ``cost_centre_id`` carries no FK on purpose
    — the ``cost_centres`` master does not exist yet.

    Carries ``org_id`` + ``company_id`` so the uniform tenant RLS policy applies
    to the child table too (ADR-0013/0016), mirroring ``ledger_entries``.
    """

    __tablename__ = "voucher_lines"
    __table_args__ = (
        # ADR-0020 §3: exactly one of debit/credit is non-zero on every line.
        CheckConstraint("(debit = 0) <> (credit = 0)", name="dr_xor_cr"),
        UniqueConstraint("voucher_id", "line_no",
                         name="uq_voucher_lines_voucher_line_no"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="CASCADE"),
        nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("ledgers.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    debit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    narration: Mapped[Optional[str]] = mapped_column(Text)
    bill_ref: Mapped[Optional[str]] = mapped_column(String(64))
    # new | against | advance | on_account
    bill_type: Mapped[Optional[str]] = mapped_column(String(16))
    cost_centre_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))

    voucher: Mapped["Voucher"] = relationship(back_populates="lines")


class VoucherGstLine(Base):
    """GST detail of a sales/purchase voucher: one row per (rate, HSN) with the
    taxable value and tax heads (plan 0018 A, ADR-0039). Written with the draft
    (or at post / by the backfill) and never changed once the voucher is posted
    (trigger ``trg_voucher_gst_lines_frozen``)."""

    __tablename__ = "voucher_gst_lines"
    __table_args__ = (
        UniqueConstraint("voucher_id", "line_no",
                         name="uq_voucher_gst_lines_voucher_line_no"),
        CheckConstraint("igst = 0 OR (cgst = 0 AND sgst = 0)",
                        name="igst_xor_cgst_sgst"),
        Index("ix_voucher_gst_lines_company_voucher", "company_id",
              "voucher_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="CASCADE"),
        nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    hsn_sac: Mapped[Optional[str]] = mapped_column(String(8))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(18, 2),
                                                   nullable=False)
    igst: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    cgst: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    sgst: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    cess: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3))
    uqc: Mapped[Optional[str]] = mapped_column(String(8))

    voucher: Mapped["Voucher"] = relationship(back_populates="gst_lines")


# ---------------------------------------------------------------------------
# Stock core (plan 0012, ADR-0030): items master, draft item lines (mutable with
# their voucher) and the immutable signed stock journal written at POST.
# ---------------------------------------------------------------------------
class StockGroup(Base):
    """A node in a company's stock-group tree (plan 0015, ADR-0035). ``name`` is
    stored NFC-normalised, unique per company case-insensitively. ``hsn_sac`` /
    ``gst_rate`` are defaults copied into items created in the group. The
    composite parent FK keeps the tree inside the company."""

    __tablename__ = "stock_groups"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_stock_groups_company_id_id"),
        ForeignKeyConstraint(
            ["company_id", "parent_id"],
            ["stock_groups.company_id", "stock_groups.id"],
            name="fk_stock_groups_company_parent", ondelete="RESTRICT"),
        Index("uq_stock_groups_company_lower_name", "company_id",
              text("lower(name)"), unique=True),
        Index("ix_stock_groups_company_parent", "company_id", "parent_id"),
        CheckConstraint("gst_rate >= 0", name="gst_rate"),
        CheckConstraint(
            "cess_rate IS NULL OR (cess_rate >= 0 AND cess_rate <= 400)",
            name="cess_rate"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    hsn_sac: Mapped[Optional[str]] = mapped_column(String(8))
    gst_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4))
    # ad-valorem cess % default for new items (plan 0018 E-C1); NULL = none
    cess_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


class StockItem(Base):
    """A stock item of a company. ``name`` is stored NFC-normalised (see
    ``app.domain.stock``) and unique per company case-insensitively.
    ``UNIQUE (company_id, id)`` is the target of the composite FKs from the
    item lines and the stock journal (no cross-company reference can be
    stored)."""

    __tablename__ = "stock_items"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_stock_items_company_id_id"),
        ForeignKeyConstraint(
            ["company_id", "group_id"],
            ["stock_groups.company_id", "stock_groups.id"],
            name="fk_stock_items_company_group", ondelete="RESTRICT"),
        Index("ix_stock_items_company_group", "company_id", "group_id"),
        Index("uq_stock_items_company_lower_name", "company_id",
              text("lower(name)"), unique=True),
        CheckConstraint("gst_rate >= 0", name="gst_rate"),
        CheckConstraint(
            "cess_rate IS NULL OR (cess_rate >= 0 AND cess_rate <= 400)",
            name="cess_rate"),
        CheckConstraint("reorder_level IS NULL OR reorder_level >= 0",
                        name="reorder_level"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    group_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    unit: Mapped[str] = mapped_column(String(8), nullable=False,
                                      server_default=text("'NOS'"))
    hsn_sac: Mapped[Optional[str]] = mapped_column(String(8))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    # ad-valorem cess % (plan 0018 E-C1); NULL = no cess
    cess_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4))
    reorder_level: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
        onupdate=func.now())


# The item's group name, loaded with the item (payloads carry it, plan 0015).
StockItem.group_name = column_property(
    select(StockGroup.name).where(StockGroup.id == StockItem.group_id)
    .correlate_except(StockGroup).scalar_subquery())


class StockItemMapping(Base):
    """How an invoice-line description resolves (plan 0012b, ADR-0031):
    ``stock_item_id`` set → that item; NULL → "not a stock item". ``party_id``
    NULL = company-wide, else that party only. ``description_key`` is the
    normalised description (``app.domain.stock_match.description_key``).
    Composite FKs keep item/party inside the company; deleting the item/party
    cascades. A mutable master (no immutability trigger)."""

    __tablename__ = "stock_item_mappings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "stock_item_id"],
            ["stock_items.company_id", "stock_items.id"],
            name="fk_stock_item_mappings_company_item", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "party_id"],
            ["parties.company_id", "parties.id"],
            name="fk_stock_item_mappings_company_party", ondelete="CASCADE"),
        Index("uq_stock_item_mappings_company_key", "company_id",
              "description_key", unique=True,
              postgresql_where=text("party_id IS NULL")),
        Index("uq_stock_item_mappings_party_key", "company_id", "party_id",
              "description_key", unique=True,
              postgresql_where=text("party_id IS NOT NULL")),
        Index("ix_stock_item_mappings_company_item", "company_id",
              "stock_item_id"),
        CheckConstraint(
            "description_key <> '' AND length(description_key) <= 120",
            name="key"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    party_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    description_key: Mapped[str] = mapped_column(Text, nullable=False)
    stock_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True))
    source_document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


class VoucherItemLine(Base):
    """One stock item line of a voucher (draft tier). ``qty`` and ``value`` are
    always positive; a contra copy (cancel / reverse / opening re-post) sets
    ``is_contra`` and ``offsets_item_line_id`` → the original line, and posting
    writes the negated stock row. ``gst_rate`` is NULL on opening lines."""

    __tablename__ = "voucher_item_lines"
    __table_args__ = (
        UniqueConstraint("voucher_id", "line_no",
                         name="uq_voucher_item_lines_voucher_line_no"),
        ForeignKeyConstraint(
            ["company_id", "stock_item_id"],
            ["stock_items.company_id", "stock_items.id"],
            name="fk_voucher_item_lines_company_item", ondelete="RESTRICT"),
        Index("ix_voucher_item_lines_company_item", "company_id",
              "stock_item_id"),
        CheckConstraint("qty > 0", name="qty"),
        CheckConstraint("value >= 0", name="value"),
        CheckConstraint("rate >= 0", name="rate"),
        CheckConstraint("is_contra = (offsets_item_line_id IS NOT NULL)",
                        name="contra"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="CASCADE"),
        nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    stock_item_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                                     nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    gst_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4))
    # the cess % the line was composed with (plan 0018 E3); NULL = none
    cess_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 4))
    is_contra: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                            server_default=text("false"))
    offsets_item_line_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("voucher_item_lines.id", ondelete="RESTRICT"))

    voucher: Mapped["Voucher"] = relationship(back_populates="items")
    # the item (same company — composite key), for its current name
    stock_item: Mapped["StockItem"] = relationship(
        primaryjoin="and_(VoucherItemLine.stock_item_id == StockItem.id, "
                    "VoucherItemLine.company_id == StockItem.company_id)",
        foreign_keys="[VoucherItemLine.stock_item_id, "
                     "VoucherItemLine.company_id]",
        viewonly=True, lazy="joined")


class StockEntry(Base):
    """One immutable, signed stock journal row (ADR-0030): one per posted item
    line. ``kind`` is the movement's ORIGINAL kind (an undo row keeps its
    original's kind and points at it with ``offsets_entry_id``). ``value``:
    opening/purchase = cost (taxable), sales = taxable sale value; a
    ``sales_return`` (credit note, qty +) / ``purchase_return`` (debit note,
    qty −) carries the note line's taxable value. Append-only:
    a BEFORE UPDATE OR DELETE trigger rejects any mutation."""

    __tablename__ = "stock_entries"
    __table_args__ = (
        UniqueConstraint("voucher_item_line_id",
                         name="uq_stock_entries_item_line"),
        ForeignKeyConstraint(
            ["company_id", "stock_item_id"],
            ["stock_items.company_id", "stock_items.id"],
            name="fk_stock_entries_company_item", ondelete="RESTRICT"),
        Index("ix_stock_entries_company_fy_item_date", "company_id", "fy_id",
              "stock_item_id", "entry_date"),
        Index("uq_stock_entries_offsets", "offsets_entry_id", unique=True,
              postgresql_where=text("offsets_entry_id IS NOT NULL")),
        CheckConstraint(
            "kind IN ('opening', 'purchase', 'sales', 'sales_return', "
            "'purchase_return')", name="kind"),
        CheckConstraint(
            "qty <> 0 AND (offsets_entry_id IS NOT NULL "
            "OR (kind IN ('sales', 'purchase_return')) = (qty < 0))",
            name="sign"),
        CheckConstraint("value = 0 OR (value > 0) = (qty > 0)",
                        name="value_sign"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    fy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("financial_years.id", ondelete="RESTRICT"),
        nullable=False)
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    voucher_item_line_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("voucher_item_lines.id", ondelete="RESTRICT"), nullable=False)
    stock_item_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                                     nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    offsets_entry_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("stock_entries.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


# ---------------------------------------------------------------------------
# Accounting engine — the immutable journal (Module 6, Phase C2). The two-tier
# ledger's SECOND tier (ADR-0020): the append-only book of record. Written ONCE,
# atomically, at POST (the posting service, ``app.services.posting``) and never
# UPDATEd or DELETEd — the immutability is guaranteed structurally by a DB
# trigger (the C2 migration), not by runtime discipline. All balances / trial
# balance / reports derive from this table by aggregation (ADR-0020 §2), so there
# is no stored running balance to drift. Grain = one row per posted voucher line
# (voucher × ledger × side), mirroring the draft ``voucher_lines`` plus posting
# metadata. Money is ``NUMERIC(18,2)`` ↔ ``Decimal`` (ADR-0021), never float.
# ---------------------------------------------------------------------------
class LedgerEntry(Base):
    """One immutable posted Dr/Cr line (ADR-0020 §1/§2). Append-only: there is no
    ``updated_at`` and the repository exposes no update/delete; a BEFORE UPDATE OR
    DELETE trigger (C2.5) rejects any mutation even via direct SQL.

    Carries the posting metadata the draft line lacks: ``fy_id``, ``entry_date``
    (the posted voucher's date), ``period_id`` (the monthly period — **nullable
    and left NULL until C3**, which builds ``financial_periods`` and stamps it;
    there is deliberately **no FK** on it yet), ``posted_by`` / ``posted_at``.
    ``line_no`` mirrors the source draft line and, with the
    ``uq_ledger_entries_voucher_line`` UNIQUE, structurally guarantees **one
    posted journal per voucher** (ADR-0025 #4's partial-unique guard — a second
    posting set for the same voucher collides), behind the posting service's
    conditional ``status='draft'`` transition.

    ``bill_ref`` / ``bill_type`` (ADR-0025 #7) and ``cost_centre_id`` (ADR-0025
    #8) are carried from the draft line as captured seams; their engines are
    deferred. ``cost_centre_id`` carries no FK (the master does not exist yet),
    mirroring ``voucher_lines``.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        # Exactly one of debit/credit non-zero, same as the draft line
        # (ADR-0020 §3) — the posted journal is a clean Dr/Cr fact table.
        CheckConstraint("(debit = 0) <> (credit = 0)", name="dr_xor_cr"),
        # One posted journal per voucher: a replayed posting set collides here
        # (ADR-0025 #4 partial-unique guard, behind the status-transition guard).
        UniqueConstraint("voucher_id", "line_no",
                         name="uq_ledger_entries_voucher_line"),
        # Balance aggregation (trial balance, ledger view — C4).
        Index("ix_ledger_entries_company_ledger", "company_id", "ledger_id"),
        Index("ix_ledger_entries_company_entry_date", "company_id", "entry_date"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    fy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("financial_years.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    voucher_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="RESTRICT"),
        nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("ledgers.id", ondelete="RESTRICT"),
        nullable=False)
    # Monthly period (ADR-0025 #6). C3 wires this: the posting service stamps it
    # from the entry date, and the FK ties it to financial_periods (RESTRICT — a
    # period that owns posted entries cannot be deleted). Nullable only so the
    # pre-C3 journal rows (stamped NULL) stay valid; every new post stamps it.
    period_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("financial_periods.id", ondelete="RESTRICT"), index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    debit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default=text("0"))
    narration: Mapped[Optional[str]] = mapped_column(Text)
    bill_ref: Mapped[Optional[str]] = mapped_column(String(64))
    bill_type: Mapped[Optional[str]] = mapped_column(String(16))
    cost_centre_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    posted_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


# ---------------------------------------------------------------------------
# Accounting engine — audit trail (Module 6, Phase C4; ERD AUDIT_LOGS). An
# append-only record of every state-changing engine action (post / cancel /
# reverse / period lock+unlock / FY close): who did it, to which entity, with a
# before/after snapshot and — for a posted-voucher correction — a required
# reason (the maker-checker trail, SRS §6). Tenant-data: carries org_id +
# company_id and is under RLS (policy in the C4 migration). Written by the engine
# services through the AuditLogRepo port; there is no update/delete path (it is a
# log). Only created_at (no updated_at) — an audit row is never edited.
# ---------------------------------------------------------------------------
class AuditLog(Base):
    """One immutable audit-trail record (ADR-0025 #6 audit hook, ERD AUDIT_LOGS).

    ``entity_type`` + ``entity_id`` name the affected row (``voucher`` /
    ``financial_period`` / ``financial_year``); ``action`` is the engine verb
    (``voucher.post`` / ``voucher.cancel`` / ``voucher.reverse`` /
    ``period.lock`` / ``period.unlock`` / ``fy.close`` …). ``before_json`` /
    ``after_json`` are compact JSON snapshots of the change. ``reason`` is NULL
    for routine actions and required (enforced in the service) for a posted-
    voucher correction. ``entity_id`` carries no FK on purpose — it is
    polymorphic across several tables, and the log must survive the entity.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        # Fetch an entity's history (audit drill-down) + company-wide listing.
        Index("ix_audit_logs_company_entity", "company_id", "entity_type",
              "entity_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                                 nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    before_json: Mapped[Optional[dict]] = mapped_column(JSONB)
    after_json: Mapped[Optional[dict]] = mapped_column(JSONB)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


# ---------------------------------------------------------------------------
# GST purchase reconciliation (plan 0018 D, contract D-C1, ADR-0039). Saved runs:
# the uploaded portal file's parsed documents, the matcher's results and the
# user's actions. Every table carries org_id + company_id under RLS, and all
# four are write-once: a BEFORE UPDATE OR DELETE trigger raises (migration
# b7d4e2a9c6f1). A result's current state is its latest action.
# ---------------------------------------------------------------------------
class GstReconRun(Base):
    """One reconciliation run: one uploaded portal file for one period."""

    __tablename__ = "gst_recon_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_gst_recon_runs_company_id_id"),
        CheckConstraint("source_kind IN ('gstr2a', 'gstr2b')",
                        name="source_kind"),
        CheckConstraint("status IN ('ready', 'failed')", name="status"),
        CheckConstraint("period_from <= period_to", name="period_range"),
        Index("ix_gst_recon_runs_company_period", "company_id", "period",
              "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    period: Mapped[str] = mapped_column(String(16), nullable=False)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    file_ref: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text)
    counts: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


class GstReconPortalRow(Base):
    """One parsed portal document (invoice / credit note / debit note) of a
    run, with its per-rate lines."""

    __tablename__ = "gst_recon_portal_rows"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_gst_recon_portal_rows_company_id_id"),
        UniqueConstraint("run_id", "row_no",
                         name="uq_gst_recon_portal_rows_run_row_no"),
        ForeignKeyConstraint(
            ["company_id", "run_id"],
            ["gst_recon_runs.company_id", "gst_recon_runs.id"],
            name="fk_gst_recon_portal_rows_company_run", ondelete="RESTRICT"),
        CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')",
            name="doc_type"),
        Index("ix_gst_recon_portal_rows_company_run", "company_id", "run_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                              nullable=False)
    row_no: Mapped[int] = mapped_column(Integer, nullable=False)
    sheet: Mapped[Optional[str]] = mapped_column(String(64))
    doc_type: Mapped[str] = mapped_column(String(12), nullable=False)
    supplier_gstin: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_name: Mapped[Optional[str]] = mapped_column(String(256))
    doc_no: Mapped[str] = mapped_column(String(64), nullable=False)
    doc_no_norm: Mapped[str] = mapped_column(String(64), nullable=False)
    doc_date: Mapped[Optional[date]] = mapped_column(Date)
    doc_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    place_of_supply: Mapped[Optional[str]] = mapped_column(String(2))
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"))
    lines: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    itc_available: Mapped[Optional[bool]] = mapped_column(Boolean)
    itc_reason: Mapped[Optional[str]] = mapped_column(Text)
    filing_period: Mapped[Optional[str]] = mapped_column(String(16))
    filing_date: Mapped[Optional[date]] = mapped_column(Date)
    flags: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class GstReconResult(Base):
    """One pairing (portal row ↔ voucher) or orphan of a run."""

    __tablename__ = "gst_recon_results"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_gst_recon_results_company_id_id"),
        ForeignKeyConstraint(
            ["company_id", "run_id"],
            ["gst_recon_runs.company_id", "gst_recon_runs.id"],
            name="fk_gst_recon_results_company_run", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "portal_row_id"],
            ["gst_recon_portal_rows.company_id", "gst_recon_portal_rows.id"],
            name="fk_gst_recon_results_company_portal_row",
            ondelete="RESTRICT"),
        CheckConstraint(
            "outcome IN ('matched', 'amount_mismatch', 'missing_in_portal', "
            "'missing_in_books', 'suggested')", name="outcome"),
        CheckConstraint(
            "match_kind IS NULL OR match_kind IN "
            "('exact', 'normalised', 'suggested')", name="match_kind"),
        CheckConstraint("portal_row_id IS NOT NULL OR voucher_id IS NOT NULL",
                        name="has_side"),
        Index("ix_gst_recon_results_company_run", "company_id", "run_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                              nullable=False)
    portal_row_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True))
    voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="RESTRICT"),
        index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    match_kind: Mapped[Optional[str]] = mapped_column(String(12))
    diffs: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    flags: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class GstReconAction(Base):
    """One user action on a result (append-only)."""

    __tablename__ = "gst_recon_actions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "run_id"],
            ["gst_recon_runs.company_id", "gst_recon_runs.id"],
            name="fk_gst_recon_actions_company_run", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "result_id"],
            ["gst_recon_results.company_id", "gst_recon_results.id"],
            name="fk_gst_recon_actions_company_result", ondelete="RESTRICT"),
        CheckConstraint(
            "action IN ('accept', 'reject', 'resolve', 'ignore', 'link')",
            name="action"),
        CheckConstraint("action <> 'link' OR voucher_id IS NOT NULL",
                        name="link_voucher"),
        Index("ix_gst_recon_actions_company_run", "company_id", "run_id",
              "at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _TenantColumns.org_fk()
    company_id: Mapped[uuid.UUID] = _TenantColumns.company_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                              nullable=False)
    result_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True),
                                                 nullable=False)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    voucher_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vouchers.id", ondelete="RESTRICT"),
        index=True)
    note: Mapped[Optional[str]] = mapped_column(Text)
    actor: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"))
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("clock_timestamp()"))
