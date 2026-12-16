"""Port: the data the retention rules need and the stamp they write
(plan 0021, ADR-0043).

Document and voucher reads run under the caller's RLS context (one company at
a time); the company / organization years are identity-plane rows. ``stamp``
never touches ``documents.updated_at`` — that column is the "status changed"
clock of failed / duplicate uploads, so a stamp must not move it.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import List, Optional, Protocol, Sequence, Tuple

from app.domain.retention import Facts


@dataclass(frozen=True)
class RetentionContext:
    """Everything company-wide the rule needs."""
    org_id: uuid.UUID
    company_id: uuid.UUID
    company_years: Optional[int]           # None = follow the organization
    org_years: int
    fy_start: Optional[date]
    fy_rows: Tuple[Tuple[date, date], ...]  # (start_date, end_date) per FY

    @property
    def years(self) -> int:
        return (self.company_years if self.company_years is not None
                else self.org_years)


@dataclass(frozen=True)
class StampedDocument:
    """A document with its current stamp and the facts the rule reads."""
    document_id: uuid.UUID
    facts: Facts
    retain_until: Optional[date]
    retention_class: Optional[str]


class RetentionRepo(Protocol):
    def context(self, company_id: uuid.UUID) -> Optional[RetentionContext]:
        """The company's years, FY start and FY ranges; None if it is gone.
        Call under the company's RLS context (the FY rows are tenant data)."""
        ...

    def documents(self, document_ids: Sequence[uuid.UUID]
                  ) -> List[StampedDocument]:
        """These documents (those visible under RLS) with their facts. One
        query; reads the database, not the session's cached objects."""
        ...

    def company_documents(self, company_id: uuid.UUID, *,
                          books_only: bool = False,
                          unstamped_only: bool = False,
                          limit: Optional[int] = None
                          ) -> List[StampedDocument]:
        """The company's documents that still hold a stored original
        (``storage_ref`` set, not deleted), oldest first. ``books_only`` keeps
        those with at least one voucher; ``unstamped_only`` those with
        ``retain_until IS NULL``."""
        ...

    def stamp(self, document_id: uuid.UUID, *, retain_until: Optional[date],
              retention_class: Optional[str]) -> None:
        """Write the stamp (both None = hold) without moving ``updated_at``."""
        ...

    def set_company_years(self, company_id: uuid.UUID,
                          years: Optional[int]) -> None:
        """``companies.document_retention_years`` (None = follow the org)."""
        ...

    def set_org_years(self, org_id: uuid.UUID, years: int) -> None:
        """``organizations.document_retention_years``."""
        ...

    def following_company_ids(self, org_id: uuid.UUID) -> List[uuid.UUID]:
        """The org's companies whose own value is NULL, ordered by id."""
        ...

    # --- nightly cleanup (BE5) ---------------------------------------------
    def lock_due(self, company_id: uuid.UUID, *, as_of: date, limit: int,
                 exclude: Sequence[uuid.UUID] = ()) -> List[uuid.UUID]:
        """Ids of the company's stored originals stamped ``retain_until <=
        as_of`` (oldest date first), row-locked until the transaction ends;
        rows another transaction holds are skipped (``FOR UPDATE SKIP
        LOCKED``). ``exclude`` leaves out ids this run has already handled."""
        ...

    def mark_original_deleted(self, document_id: uuid.UUID, *,
                              at: datetime) -> None:
        """After the object is gone: clear ``storage_ref`` and set
        ``original_deleted_at``. ``retain_until`` / ``retention_class`` /
        ``content_sha256`` stay (duplicate detection keeps working);
        ``updated_at`` is not moved."""
        ...
