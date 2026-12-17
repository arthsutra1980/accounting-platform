"""Port: companies (books under an org — ADR-0016).

Supersedes the Phase-0 ``ClientRepository``: a company is what used to be a
"client". ``data`` dicts carry the same identity fields the old clients API
used (name, gstin, state_code, pan, registration_type, address, pincode,
stock_enabled, fy_start), so the normalisation (``fill_state_code``) and the
"one GSTIN per org" rule port straight over.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Protocol
import uuid

from .dto import Company


class DuplicateGSTIN(ValueError):
    """A save would put the same GSTIN on two companies in one org. Callers
    (onboarding / company API) catch this to return 409, so it lives on the port."""


class CompanyRepo(Protocol):
    def get(self, company_id: uuid.UUID) -> Optional[Company]: ...

    def list_in_active_orgs(self) -> List[Company]:
        """Every company whose org is not suspended."""
        ...

    def list_all(self) -> List[Company]:
        """Every company of every org. For system maintenance jobs only (the
        stale-extraction sweep) — never to answer a request."""
        ...

    def list_for_org(self, org_id: uuid.UUID) -> List[Company]: ...

    def find_by_gstin(self, org_id: uuid.UUID, gstin: str) -> Optional[Company]: ...

    def create(self, org_id: uuid.UUID, data: Dict) -> Company:
        """Add a company to an org; raises ``DuplicateGSTIN`` on a clash."""
        ...

    def update(self, company_id: uuid.UUID, data: Dict) -> Optional[Company]:
        """Edit a company; raises ``DuplicateGSTIN`` on a clash. None if absent."""
        ...

    def set_storage_limit(self, company_id: uuid.UUID, *, mode: str,
                          limit_bytes: Optional[int]) -> Company:
        """``limit_bytes`` is set only for mode ``custom`` (plan 0023 AC8)."""
        ...
