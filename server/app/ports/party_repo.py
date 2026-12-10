"""Port: parties (customer/supplier identity — ADR-0025 addendum, Phase C0).

A party holds **identity only**; its balance lives on its control ledger
(``ledgers.party_id`` → the party). Tenant-data under RLS. Party names are unique
within a company case-insensitively — a duplicate raises ``DuplicatePartyName``
so the API/caller can surface a 409 (mirrors ``DuplicateGSTIN`` on
``company_repo``). A GSTIN (stored normalised: upper-case, no spaces) names at
most one party per company — a clash raises ``DuplicatePartyGstin`` (plan 0011
BE2; both enforced by DB indexes).
"""
from __future__ import annotations

import uuid
from typing import Collection, List, Optional, Protocol

from .dto import Party


class DuplicatePartyName(ValueError):
    """Two parties with the same name in one company. Callers catch this to
    return 409; it lives on the port so adapters and services share it."""


class DuplicatePartyGstin(ValueError):
    """Two parties with the same (normalised) GSTIN in one company (→ 409)."""


class PartyRepo(Protocol):
    def get(self, party_id: uuid.UUID) -> Optional[Party]: ...

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[Party]:
        """The party with this name, compared case-insensitively."""
        ...

    def find_by_gstin(self, company_id: uuid.UUID,
                      gstin: str) -> Optional[Party]:
        """The party holding this GSTIN (pass it normalised), if any."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[Party]: ...

    def existing_names(self, company_id: uuid.UUID,
                       names: Collection[str]) -> set[str]:
        """Which of ``names`` are parties of the company (exact match), in one
        query; the inbox list asks this for a whole page at once."""
        ...

    def existing_gstins(self, company_id: uuid.UUID,
                        gstins: Collection[str]) -> set[str]:
        """Which of ``gstins`` (normalised) a party of the company holds, in
        one query."""
        ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               party_type: str = "both", gstin: Optional[str] = None,
               state_code: str = "", pan: Optional[str] = None,
               address: Optional[str] = None, pincode: Optional[str] = None,
               registration_type: str = "Regular",
               reverse_charge_default: bool = False) -> Party:
        """Add a party; raises ``DuplicatePartyName`` on a name clash and
        ``DuplicatePartyGstin`` on a GSTIN clash."""
        ...

    def update(self, party_id: uuid.UUID, changes: dict) -> Party:
        """Apply column changes (name, gstin, state_code, pan, address,
        pincode, registration_type); raises ``DuplicatePartyName`` /
        ``DuplicatePartyGstin``."""
        ...

    def lock(self, party_id: uuid.UUID) -> None:
        """Row-lock the party for the rest of the transaction."""
        ...

    def delete(self, party_id: uuid.UUID) -> bool:
        """Delete a party (its ledger must be deleted first)."""
        ...
