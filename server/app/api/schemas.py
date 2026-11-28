"""Request bodies for the server API."""
from __future__ import annotations

import uuid
from typing import List, Literal, Optional

from pydantic import BaseModel

from shared.models import Invoice


class InvoiceBatch(BaseModel):
    invoices: List[Invoice]


# --- onboarding & management (ADR-0016/0017) --------------------------------
class OrgIn(BaseModel):
    name: str
    org_type: Literal["business", "ca_firm"] = "business"


class CompanyCreateIn(BaseModel):
    """Minimal company identity (ADR-0017): legal name, GSTIN (→ state), PAN,
    FY start. The rest defaults; rich masters setup is a later module."""
    name: str
    gstin: str = ""
    state_code: str = ""          # derived from GSTIN if blank
    pan: str = ""
    registration_type: str = "Regular"
    address: str = ""
    pincode: str = ""
    stock_enabled: bool = True
    fy_start: Optional[str] = None   # ISO date


class GrantIn(BaseModel):
    """One (company, role) grant in an invitation. ``company_id=None`` = an
    org-scoped role (admin over all companies)."""
    company_id: Optional[uuid.UUID] = None
    role: str


class InviteIn(BaseModel):
    email: str
    grants: List[GrantIn]


class AcceptInviteIn(BaseModel):
    token: str


class ManageUserIn(BaseModel):
    """Reassign a membership's role/company, or revoke it (soft-deactivate)."""
    membership_id: uuid.UUID
    action: Literal["reassign", "revoke"]
    role: Optional[str] = None
    company_id: Optional[uuid.UUID] = None


class SetActiveOrgIn(BaseModel):
    org_id: uuid.UUID


class SetActiveCompanyIn(BaseModel):
    company_id: uuid.UUID


# --- accounting engine (Module 6, Phase C4.4) -------------------------------
# Money crosses the API as a STRING and is turned into a Decimal server-side via
# app.domain.money (ADR-0021 — never through a float). A JSON number would risk a
# float round-trip, so debit/credit are strings like "1180.00".
class VoucherLineIn(BaseModel):
    """One draft Dr/Cr line. Exactly one of debit/credit must be non-zero (the
    service + DB CHECK enforce it); amounts are decimal strings."""
    ledger_id: uuid.UUID
    debit: str = "0"
    credit: str = "0"
    narration: Optional[str] = None
    bill_ref: Optional[str] = None
    bill_type: Optional[str] = None
    cost_centre_id: Optional[uuid.UUID] = None


class VoucherDraftIn(BaseModel):
    """Create a draft voucher (no ledger impact until POST)."""
    fy_id: uuid.UUID
    voucher_type_id: uuid.UUID
    date: str                              # ISO date
    lines: List[VoucherLineIn]
    narration: Optional[str] = None
    source: Literal["manual", "extraction"] = "manual"
    source_document_id: Optional[uuid.UUID] = None


class VoucherDraftEditIn(BaseModel):
    """Edit a draft's header and/or replace its lines (drafts only)."""
    date: Optional[str] = None
    narration: Optional[str] = None
    lines: Optional[List[VoucherLineIn]] = None


class CancelVoucherIn(BaseModel):
    """Cancel a posted voucher — ``reason`` is required (audited, C4.3)."""
    reason: str
    narration: Optional[str] = None


class ReverseVoucherIn(BaseModel):
    """Reverse a posted voucher as of ``reversal_date`` — ``reason`` required."""
    reversal_date: str                     # ISO date
    reason: str
    narration: Optional[str] = None


class FinancialYearIn(BaseModel):
    """Create a financial year (seeds its 12 open monthly periods) + ensures the
    company's masters-lite chart of accounts is seeded."""
    start_date: str                        # ISO date
    end_date: str                          # ISO date
    label: str


class PeriodActionIn(BaseModel):
    """Lock / unlock a monthly period. ``reason`` is optional but recommended."""
    reason: Optional[str] = None


class FYCloseIn(BaseModel):
    """Close this FY and carry opening balances into ``new_fy_id``."""
    new_fy_id: uuid.UUID
