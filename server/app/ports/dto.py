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
from decimal import Decimal
from typing import List, Optional


@dataclass(frozen=True)
class Org:
    id: uuid.UUID
    name: str
    org_type: str
    pan: Optional[str]
    address: Optional[str]
    created_at: Optional[datetime] = None
    document_retention_years: int = 8
    status: str = "active"                      # active | suspended
    suspended_at: Optional[datetime] = None
    suspended_by: Optional[uuid.UUID] = None
    suspension_reason: Optional[str] = None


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
    gst_filing_frequency: str = "monthly"
    document_retention_years: Optional[int] = None   # None = follow the org
    storage_limit_mode: str = "default"         # default | custom | unlimited
    storage_limit_bytes: Optional[int] = None   # set only when custom


@dataclass(frozen=True)
class User:
    id: uuid.UUID
    email: str
    google_sub: Optional[str]
    name: Optional[str]
    status: str
    is_platform_admin: bool = False
    suspended_at: Optional[datetime] = None
    suspended_by: Optional[uuid.UUID] = None
    suspension_reason: Optional[str] = None
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class PlatformAuditLog:
    id: uuid.UUID
    created_at: datetime
    actor_user_id: Optional[uuid.UUID]          # None = the CLI
    actor_label: str
    action: str
    target_type: str
    target_id: uuid.UUID
    reason: Optional[str]
    before_json: Optional[dict]
    after_json: Optional[dict]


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
class FinancialYear:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    start_date: date
    end_date: date
    label: str
    status: str


@dataclass(frozen=True)
class FinancialPeriod:
    """One monthly period of a financial year (ADR-0025 #6, Phase C3). ``month``
    is the 1..12 index from the FY start; ``status`` is ``open | locked``. A
    posting into a ``locked`` period is refused unless an authorised role unlocks
    it (``locked_by`` / ``locked_at`` record who/when)."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    fy_id: uuid.UUID
    month: int
    status: str
    locked_by: Optional[uuid.UUID] = None
    locked_at: Optional[datetime] = None


@dataclass(frozen=True)
class AccountGroup:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    parent_id: Optional[uuid.UUID]
    name: str
    nature: str
    is_system: bool


@dataclass(frozen=True)
class Party:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    name: str
    party_type: str
    gstin: Optional[str]
    state_code: str
    pan: Optional[str]
    address: Optional[str]
    pincode: Optional[str]
    registration_type: str
    reverse_charge_default: bool = False       # plan 0018 E-C1


@dataclass(frozen=True)
class Ledger:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    account_group_id: uuid.UUID
    party_id: Optional[uuid.UUID]
    name: str
    code: Optional[str]
    is_system: bool


@dataclass(frozen=True)
class VoucherType:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    name: str
    code: str
    nature: str
    number_prefix: str
    number_width: int
    is_system: bool


@dataclass(frozen=True)
class VoucherLine:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    voucher_id: uuid.UUID
    ledger_id: uuid.UUID
    line_no: int
    debit: Decimal
    credit: Decimal
    narration: Optional[str]
    bill_ref: Optional[str]
    bill_type: Optional[str]
    cost_centre_id: Optional[uuid.UUID]


@dataclass(frozen=True)
class Voucher:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    fy_id: uuid.UUID
    voucher_type_id: uuid.UUID
    number: Optional[str]
    date: date
    status: str
    narration: Optional[str]
    source: str
    source_document_id: Optional[uuid.UUID]
    source_item_key: Optional[int]
    cancelled_by_voucher_id: Optional[uuid.UUID]
    reverses_voucher_id: Optional[uuid.UUID]
    reversal_voucher_id: Optional[uuid.UUID]
    created_by: Optional[uuid.UUID]
    posted_by: Optional[uuid.UUID]
    posted_at: Optional[datetime]
    created_at: Optional[datetime] = None
    lines: List[VoucherLine] = field(default_factory=list)
    items: List["VoucherItemLine"] = field(default_factory=list)
    # GST identity (plan 0018 A, ADR-0039); ``nature`` is the voucher type's.
    party_invoice_no: Optional[str] = None
    party_invoice_date: Optional[date] = None
    external_invoice_no: Optional[str] = None
    place_of_supply: Optional[str] = None
    party_gstin: Optional[str] = None
    gst_detail_status: Optional[str] = None
    gst_lines: List["VoucherGstLine"] = field(default_factory=list)
    nature: Optional[str] = None
    # Credit / debit notes (plan 0018 B): the invoice a note is against, its
    # number, the original's invoice no./date and why the note was issued.
    against_voucher_id: Optional[uuid.UUID] = None
    against_voucher_number: Optional[str] = None
    original_invoice_no: Optional[str] = None
    original_invoice_date: Optional[date] = None
    note_reason: Optional[str] = None
    reverse_charge: bool = False               # plan 0018 E-C1


@dataclass(frozen=True)
class StockItem:
    """A stock item (plan 0012). ``name`` is the stored, normalised form."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    name: str
    unit: str
    hsn_sac: Optional[str]
    gst_rate: Decimal
    reorder_level: Optional[Decimal]
    created_by: Optional[uuid.UUID] = None
    created_at: Optional[datetime] = None
    group_id: Optional[uuid.UUID] = None           # stock group (plan 0015)
    group_name: Optional[str] = None
    cess_rate: Optional[Decimal] = None            # plan 0018 E-C1


@dataclass(frozen=True)
class StockGroup:
    """A stock group (plan 0015, ADR-0035). ``hsn_sac`` / ``gst_rate`` are the
    defaults copied into items created in it."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    parent_id: Optional[uuid.UUID]
    name: str
    hsn_sac: Optional[str]
    gst_rate: Optional[Decimal]
    cess_rate: Optional[Decimal] = None            # plan 0018 E-C1


@dataclass(frozen=True)
class StockMapping:
    """A description → item (or → not stock when ``stock_item_id`` is None)
    mapping, company-wide (``party_id`` None) or for one party (plan 0012b)."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    party_id: Optional[uuid.UUID]
    description_key: str
    stock_item_id: Optional[uuid.UUID]
    source_document_id: Optional[uuid.UUID]
    created_by: Optional[uuid.UUID]
    created_at: Optional[datetime]
    updated_by: Optional[uuid.UUID]
    updated_at: Optional[datetime]


@dataclass(frozen=True)
class VoucherGstLine:
    """One (rate, HSN) row of a sales/purchase voucher's GST detail (plan 0018)."""
    line_no: int
    hsn_sac: Optional[str]
    gst_rate: Decimal
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal = Decimal("0.00")
    qty: Optional[Decimal] = None
    uqc: Optional[str] = None


@dataclass(frozen=True)
class VoucherItemLine:
    """One stock item line of a voucher (draft tier, plan 0012). ``qty`` and
    ``value`` are positive; ``is_contra`` lines undo ``offsets_item_line_id``."""
    id: uuid.UUID
    voucher_id: uuid.UUID
    line_no: int
    stock_item_id: uuid.UUID
    qty: Decimal
    unit: str
    rate: Decimal
    value: Decimal
    gst_rate: Optional[Decimal]
    is_contra: bool = False
    offsets_item_line_id: Optional[uuid.UUID] = None
    item_name: Optional[str] = None           # the item's current name
    cess_rate: Optional[Decimal] = None       # plan 0018 E3


@dataclass(frozen=True)
class StockEntry:
    """One immutable, signed stock journal row (plan 0012, ADR-0030)."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    fy_id: uuid.UUID
    voucher_id: uuid.UUID
    voucher_item_line_id: uuid.UUID
    stock_item_id: uuid.UUID
    entry_date: date
    kind: str
    qty: Decimal
    value: Decimal
    offsets_entry_id: Optional[uuid.UUID] = None


@dataclass(frozen=True)
class LedgerEntry:
    """One immutable posted journal line (ADR-0020). A read snapshot of a
    ``ledger_entries`` row; the posted journal is never mutated through a DTO."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    fy_id: uuid.UUID
    voucher_id: uuid.UUID
    ledger_id: uuid.UUID
    period_id: Optional[uuid.UUID]
    line_no: int
    entry_date: date
    debit: Decimal
    credit: Decimal
    narration: Optional[str]
    bill_ref: Optional[str]
    bill_type: Optional[str]
    cost_centre_id: Optional[uuid.UUID]
    posted_by: Optional[uuid.UUID]
    posted_at: Optional[datetime] = None


@dataclass(frozen=True)
class AuditLog:
    """One immutable audit-trail record (Phase C4, ERD AUDIT_LOGS). Written when
    an engine action changes state (post / cancel / reverse / period lock+unlock
    / FY close); ``before_json`` / ``after_json`` snapshot the change and
    ``reason`` is required for posted-voucher corrections (cancel/reverse)."""
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    actor_user_id: Optional[uuid.UUID]
    entity_type: str
    entity_id: uuid.UUID
    action: str
    before_json: Optional[dict]
    after_json: Optional[dict]
    reason: Optional[str]
    created_at: Optional[datetime] = None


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
    content_sha256: Optional[str] = None
    byte_size: Optional[int] = None
    content_type: Optional[str] = None
    extraction_attempts: int = 0
    party_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    discarded_at: Optional[datetime] = None
    retain_until: Optional[date] = None
    retention_class: Optional[str] = None
    original_deleted_at: Optional[datetime] = None


@dataclass(frozen=True)
class PlatformSetting:
    key: str
    value: dict
    updated_at: datetime
    updated_by: Optional[uuid.UUID]
