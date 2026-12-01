"""Port: ledgers (posting accounts under a group — Phase C0).

Tenant-data under RLS. A ledger belongs to one account group; a system ledger
carries a stable ``code`` (the resolution key used by the C5 bridge + reports);
a per-party AR/AP control ledger carries ``party_id`` (→ its ``parties`` row).
Ledger names are unique within a company case-insensitively (DB index on
``lower(name)``, plan 0011 BE2) — a duplicate raises ``DuplicateLedgerName``. ``find_by_code`` / ``find_by_name`` make seeding +
per-rate-nominal resolution idempotent (find-or-create).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Collection, Dict, List, Optional, Protocol

from .dto import Ledger


@dataclass(frozen=True)
class LedgerUsage:
    """Whether a ledger is referenced by the posted journal (any FY) and/or by
    any voucher line (drafts included) — plan 0011's move/delete gates."""

    has_entries: bool
    has_lines: bool


class DuplicateLedgerName(ValueError):
    """Two ledgers with the same name in one company. Callers catch this to
    return 409; it lives on the port so adapters and services share it."""


class LedgerInUse(ValueError):
    """A delete hit a row that references the ledger (FK RESTRICT) (→ 409)."""


class LedgerRepo(Protocol):
    def get(self, ledger_id: uuid.UUID) -> Optional[Ledger]: ...

    def lock(self, ledger_id: uuid.UUID) -> None:
        """Row-lock the ledger for the rest of the transaction."""
        ...

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[Ledger]:
        """The ledger with this name, compared case-insensitively."""
        ...

    def find_by_party(self, party_id: uuid.UUID) -> Optional[Ledger]:
        """The party's control ledger (``ledgers.party_id``), if any."""
        ...

    def find_by_code(self, company_id: uuid.UUID,
                     code: str) -> Optional[Ledger]:
        """The system ledger with this stable code, if any (never by name)."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[Ledger]: ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               account_group_id: uuid.UUID, name: str,
               code: Optional[str] = None, is_system: bool = False,
               party_id: Optional[uuid.UUID] = None) -> Ledger:
        """Add a ledger; raises ``DuplicateLedgerName`` on a name clash."""
        ...

    def usage(self, company_id: uuid.UUID, *,
              ledger_ids: Optional[Collection[uuid.UUID]] = None
              ) -> Dict[uuid.UUID, LedgerUsage]:
        """``{ledger_id: LedgerUsage}`` for the company's ledgers (or just
        ``ledger_ids``) in ONE query."""
        ...

    def update(self, ledger_id: uuid.UUID, *, name: Optional[str] = None,
               account_group_id: Optional[uuid.UUID] = None) -> Ledger:
        """Rename and/or move a ledger; raises ``DuplicateLedgerName``."""
        ...

    def delete(self, ledger_id: uuid.UUID) -> bool:
        """Delete a ledger; raises ``LedgerInUse`` if anything references
        it. False if it did not exist."""
        ...
