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
