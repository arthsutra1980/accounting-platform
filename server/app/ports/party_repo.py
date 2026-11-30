"""Port: parties (customer/supplier identity — ADR-0025 addendum, Phase C0).

A party holds **identity only**; its balance lives on its control ledger
(``ledgers.party_id`` → the party). Tenant-data under RLS. Party names are unique
within a company — a duplicate raises ``DuplicatePartyName`` so the API/caller
can surface a 409 (mirrors ``DuplicateGSTIN`` on ``company_repo``).
"""
from __future__ import annotations

import uuid
from typing import Collection, List, Optional, Protocol

from .dto import Party


class DuplicatePartyName(ValueError):
    """Two parties with the same name in one company. Callers catch this to
    return 409; it lives on the port so adapters and services share it."""


class PartyRepo(Protocol):
    def get(self, party_id: uuid.UUID) -> Optional[Party]: ...

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[Party]: ...

    def list_for_company(self, company_id: uuid.UUID) -> List[Party]: ...

    def existing_names(self, company_id: uuid.UUID,
                       names: Collection[str]) -> set[str]:
        """Which of ``names`` are parties of the company (exact match), in one
        query; the inbox list asks this for a whole page at once."""
        ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               party_type: str = "both", gstin: Optional[str] = None,
               state_code: str = "", pan: Optional[str] = None,
               address: Optional[str] = None, pincode: Optional[str] = None,
               registration_type: str = "Regular") -> Party:
        """Add a party; raises ``DuplicatePartyName`` on a name clash."""
        ...
