"""Port: saved GST reconciliation runs (plan 0018 D, contract D-C1).

Write-once tables: a run, its portal documents and results are inserted
together; actions are appended. There is no update or delete path (the DB
triggers refuse both). Reads are RLS-scoped to the active company.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Collection, Dict, List, Optional, Protocol, Sequence

from app.domain import gst_recon as g


@dataclass(frozen=True)
class Run:
    id: uuid.UUID
    org_id: uuid.UUID
    company_id: uuid.UUID
    period: str
    period_from: date
    period_to: date
    source_kind: str
    file_name: str
    file_ref: str
    file_sha256: str
    config: dict
    status: str
    error: Optional[str]
    counts: dict
    created_by: Optional[uuid.UUID]
    created_at: datetime
    created_by_name: Optional[str] = None


@dataclass(frozen=True)
class StoredResult:
    id: uuid.UUID
    portal_row_id: Optional[uuid.UUID]
    voucher_id: Optional[uuid.UUID]
    outcome: str
    match_kind: Optional[str]
    diffs: dict = field(default_factory=dict)
    flags: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class StoredAction:
    id: uuid.UUID
    run_id: uuid.UUID
    result_id: uuid.UUID
    action: str
    voucher_id: Optional[uuid.UUID]
    note: Optional[str]
    actor: Optional[uuid.UUID]
    at: datetime

    def saved(self) -> g.SavedAction:
        return g.SavedAction(result_id=self.result_id, action=self.action,
                             voucher_id=self.voucher_id)


@dataclass(frozen=True)
class NewResult:
    portal_row_no: Optional[int]
    voucher_id: Optional[uuid.UUID]
    outcome: str
    match_kind: Optional[str]
    diffs: dict
    flags: List[str]


class GstReconRepo(Protocol):
    def create_run(self, *, run_id: uuid.UUID, org_id: uuid.UUID,
                   company_id: uuid.UUID, period: str, period_from: date,
                   period_to: date, source_kind: str, file_name: str,
                   file_ref: str, file_sha256: str, config: dict,
                   counts: dict, created_by: Optional[uuid.UUID],
                   portal_rows: Sequence[g.PortalInvoice],
                   results: Sequence[NewResult]) -> Run:
        """Insert a ready run with its portal documents and results."""
        ...

    def get_run(self, run_id: uuid.UUID) -> Optional[Run]: ...

    def lock_run(self, run_id: uuid.UUID) -> Optional[Run]:
        """``SELECT … FOR UPDATE`` (serialises actions on one run)."""
        ...

    def list_runs(self, company_id: uuid.UUID,
                  period: Optional[str] = None) -> List[Run]:
        """Newest first."""
        ...

    def latest_ready_run(self, company_id: uuid.UUID,
                         period: str) -> Optional[Run]: ...

    def portal_rows(self, run_id: uuid.UUID
                    ) -> Dict[uuid.UUID, g.PortalInvoice]: ...

    def results(self, run_id: uuid.UUID) -> List[StoredResult]: ...

    def actions(self, run_id: uuid.UUID) -> List[StoredAction]:
        """In the order they were recorded."""
        ...

    def add_action(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                   run_id: uuid.UUID, result_id: uuid.UUID, action: str,
                   voucher_id: Optional[uuid.UUID], note: Optional[str],
                   actor: Optional[uuid.UUID]) -> StoredAction: ...

    def paired_elsewhere(self, company_id: uuid.UUID,
                         voucher_ids: Collection[uuid.UUID], *,
                         other_than_period: str) -> set:
        """Of ``voucher_ids``, those paired with a portal document in a ready
        run of another period: a matched / amount-mismatch result, an accepted
        suggestion, or a current link."""
        ...
