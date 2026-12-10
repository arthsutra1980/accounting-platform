"""Request bodies for the server API."""
from __future__ import annotations

import math
import uuid
from typing import Annotated, Any, List, Literal, Optional

from pydantic import (BaseModel, ConfigDict, Field, StringConstraints,
                      model_validator)

from shared.models import Invoice


class InvoiceBatch(BaseModel):
    invoices: List[Invoice]


# --- documents: upload results + reviewed reading (plan 0005, D1.0) ---------
class UploadedDocumentOut(BaseModel):
    """One uploaded file and the invoices read from it. When ``duplicate`` is
    true nothing was saved: the other fields are those of the document that
    already holds these bytes."""
    id: uuid.UUID
    filename: str
    status: str                            # see app.domain.document_status
    invoices: List[Invoice]
    duplicate: bool


class UploadResultOut(BaseModel):
    """Response of ``/extract``, in upload order."""
    documents: List[UploadedDocumentOut]


class ReviewedLineItemIn(BaseModel):
    """One line as printed. The nominal ``ledger`` is derived, so not accepted."""
    model_config = ConfigDict(allow_inf_nan=False)

    description: str = ""
    hsn_sac: str = ""
    quantity: Optional[float] = None
    unit: str = ""
    rate: Optional[float] = None
    disc_pct: Optional[float] = None
    taxable_value: Optional[float] = None
    gst_rate: Optional[float] = None
    amount: Optional[float] = None


class ReviewedInvoiceIn(BaseModel):
    """The editable (printed) facts of one invoice. An omitted or null field is
    left as stored. Other ``Invoice`` fields sent by a client (journal, tax,
    exceptions, …) are ignored: the server recomputes them."""
    model_config = ConfigDict(allow_inf_nan=False)

    direction: Optional[Literal["purchase", "sale", "unknown"]] = None
    party_name: Optional[str] = None
    party_gstin: Optional[str] = None
    party_state_code: Optional[str] = None
    party_state: Optional[str] = None
    party_address: Optional[str] = None
    party_pincode: Optional[str] = None
    party_registration_type: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None     # YYYY-MM-DD
    place_of_supply: Optional[str] = None
    place_of_supply_code: Optional[str] = None
    items: Optional[List[ReviewedLineItemIn]] = None
    taxable_total: Optional[float] = None  # only used when there are no items
    invoice_total: Optional[float] = None


def _defuse_non_finite(value):
    """Swap NaN / Infinity for ``{}``, which fails type validation just the same.
    Left in place, FastAPI's 422 body would echo it, fail to serialise it as
    JSON and answer 500 instead."""
    if isinstance(value, float) and not math.isfinite(value):
        return {}
    if isinstance(value, dict):
        return {k: _defuse_non_finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_defuse_non_finite(v) for v in value]
    return value


class ReviewedExtractionIn(BaseModel):
    """One entry per stored invoice, in the stored order."""
    invoices: List[ReviewedInvoiceIn]

    @model_validator(mode="before")
    @classmethod
    def _finite_only(cls, data):
        return _defuse_non_finite(data)


class BridgeItemOut(BaseModel):
    """What the bridge did with the invoice at ``invoice_index``. An error has no
    voucher, except ``VOUCHER_CANCELLED``, which names the cancelled one."""
    invoice_index: int
    status: Literal["created", "existing", "error"]
    voucher_id: Optional[uuid.UUID]
    voucher_status: Optional[str]
    error_code: Optional[str]
    message: Optional[str]


class BridgeResultOut(BaseModel):
    """One entry per invoice, in the stored order."""
    items: List[BridgeItemOut]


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
    # Required when source='extraction' (the invoice's position in the
    # document's reading), rejected otherwise.
    source_item_key: Optional[int] = Field(None, ge=0, le=2**31 - 1)


class VoucherDraftEditIn(BaseModel):
    """Edit a draft's header and/or replace its lines (drafts only). The three
    invoice fields (plan 0018 A-C2) are validated in
    ``manual_entry.parse_identity``; only those sent are changed, ``""``
    clears."""
    date: Optional[str] = None
    narration: Optional[str] = None
    lines: Optional[List[VoucherLineIn]] = None
    party_invoice_no: Any = None
    party_invoice_date: Any = None
    external_invoice_no: Any = None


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


# A mandatory audit reason: surrounding whitespace does not count.
AuditReason = Annotated[str, StringConstraints(strip_whitespace=True,
                                               min_length=5)]


class FYLockIn(BaseModel):
    """Finally lock a closed FY. Irreversible, so the caller echoes the year's
    label as confirmation and states why."""
    confirm_label: str
    reason: AuditReason


class RegenerateOpeningIn(FYCloseIn):
    """Re-derive the opening balances this (closed) FY carried into
    ``new_fy_id``."""
    reason: AuditReason


# --- plan 0009: New entry (contract C3 / C4) ---------------------------------
class LedgerCreateIn(BaseModel):
    """``POST /ledgers`` (contract C3). Every field is a plain optional string so
    the service owns validation and every 422 carries a string ``detail``;
    fields irrelevant to ``kind`` are ignored (extra keys too)."""
    kind: Optional[str] = None
    name: Optional[str] = None
    account_group_id: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    # plan 0018 E-C4 (kind supplier; a bool, checked by the service)
    reverse_charge_default: Any = None


class EntryIntentIn(BaseModel):
    """``POST /entries/preview`` and ``POST /entries`` (contract C4/C5). Values
    are taken as sent (``Any``) and validated by type in
    ``app.domain.manual_entry.parse_intent`` so every 422 has a string
    ``detail``; fields irrelevant to the type — and unknown keys — are ignored."""
    model_config = ConfigDict(extra="ignore")

    type: Any = None
    fy_id: Any = None
    date: Any = None
    narration: Any = None
    party_ledger_id: Any = None
    taxable_value: Any = None
    gst_rate: Any = None
    place_of_supply: Any = None
    amount: Any = None
    cash_bank_ledger_id: Any = None
    pay_to: Any = None
    expense_ledger_id: Any = None
    items: Any = None                 # plan 0012 S5 ("With items")
    # plan 0018 A-C1 (validated in manual_entry.parse_intent)
    party_invoice_no: Any = None
    party_invoice_date: Any = None
    external_invoice_no: Any = None
    # plan 0018 B-C3: credit / debit notes (validated in parse_intent)
    against_voucher_id: Any = None
    original_invoice_no: Any = None
    original_invoice_date: Any = None
    note_reason: Any = None
    # plan 0018 E-C3: inward reverse charge; cess (validated in parse_intent)
    reverse_charge: Any = None
    cess_rate: Any = None
