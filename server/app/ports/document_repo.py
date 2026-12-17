"""Port: documents (the first tenant-data table — ADR-0018).

Every method operates under the request's RLS context (set by
``tenant_context``): reads and writes are already scoped to the active org +
company by Postgres, so the adapter does not re-filter by tenant. ``org_id`` /
``company_id`` are still passed on create so the row is written for the active
tenant (and the RLS ``WITH CHECK`` is satisfied).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import EllipsisType
from typing import Collection, Dict, List, Optional, Protocol, Tuple
import uuid

from .dto import Document


class DocumentRepo(Protocol):
    def get(self, document_id: uuid.UUID) -> Optional[Document]: ...

    def get_for_update(self, document_id: uuid.UUID) -> Optional[Document]:
        """``get`` plus a row lock held until the transaction ends, so bridging
        and reviewing one document cannot interleave."""
        ...

    def find_by_content_for_upload(self, company_id: uuid.UUID, *,
                                   content_sha256: str,
                                   kind: str) -> Optional[Document]:
        """The company's oldest document of ``kind`` holding these bytes, not
        counting ``failed`` or discarded ones. First locks (company, hash)
        until the transaction ends, so two uploads of one file cannot both find
        nothing. Never matches another company's row."""
        ...

    def find_by_invoice_for_extraction(
            self, company_id: uuid.UUID, *, party_gstin: str,
            invoice_number: str,
            exclude_id: uuid.UUID) -> Optional[Document]:
        """The company's oldest successfully read ``invoice`` document, other
        than ``exclude_id``, with this normalised identity; ``queued``,
        ``processing``, ``failed``, ``rejected_duplicate`` and discarded ones
        do not count. First takes a transaction-scoped advisory lock on
        (company, identity), so two writers of one invoice (extraction jobs or
        reviewed-reading saves, plan 0008 BE4) cannot both find nothing; hold
        the transaction open until the identity is written. Never matches
        another company's row."""
        ...

    def find_by_invoice(
            self, company_id: uuid.UUID, *, party_gstin: str,
            invoice_number: str,
            exclude_id: uuid.UUID) -> Optional[Document]:
        """``find_by_invoice_for_extraction`` without its lock, for reads."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[Document]:
        """Documents for a company (RLS already scopes to the active company),
        without the discarded ones."""
        ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, filename: str,
               kind: str = "invoice", status: str = "uploaded",
               created_by: Optional[uuid.UUID] = None,
               extraction_json: Optional[dict] = None,
               storage_ref: Optional[str] = None,
               content_sha256: Optional[str] = None,
               byte_size: Optional[int] = None,
               content_type: Optional[str] = None) -> Document: ...

    def set_storage_ref(self, document_id: uuid.UUID,
                        storage_ref: str) -> Document:
        """Point a row at its stored original (``scheme:key``). Separate from
        ``create`` because the key contains the new row's id."""
        ...

    def update_extraction(self, document_id: uuid.UUID, *,
                          extraction_json: Optional[dict], status: str,
                          identity: Optional[Tuple[str, str]]
                          | EllipsisType = ...) -> Document:
        """Write a reading and status. ``identity`` (party GSTIN, invoice
        number; None clears both) is written with it when given; left out
        (``...``), the stored identity is kept."""
        ...

    def transition_status(self, document_id: uuid.UUID, *, status: str,
                          allowed_from: Collection[str]) -> int:
        """``UPDATE ... SET status WHERE id AND status IN allowed_from``.
        Returns the affected row count (0 = left as it was)."""
        ...

    def discard(self, document_id: uuid.UUID, *,
                refused_from: Collection[str]) -> int:
        """Soft-delete: stamp ``discarded_at`` unless it is already set or the
        status is in ``refused_from``. The row and its original are kept.
        Returns the affected row count."""
        ...

    def requeue(self, document_id: uuid.UUID, *,
                allowed_from: Collection[str],
                stale_after: Optional[timedelta] = None) -> int:
        """Send a not-discarded document whose status is in ``allowed_from``
        back to ``queued`` with a fresh retry budget, clearing its reading and
        invoice identity. With ``stale_after``, a ``queued`` / ``processing``
        one untouched that long (the stale sweep's rule, checked in the same
        statement) is sent back too, keeping its attempt number so the
        abandoned attempt cannot settle over the new one. Returns the affected
        row count."""
        ...

    def storage_usage(self, company_id: uuid.UUID) -> Tuple[int, int]:
        """``(bytes, documents)`` of the originals the company still keeps
        (stored and not deleted by retention), discarded ones included."""
        ...

    def lock_storage(self, company_id: uuid.UUID) -> None:
        """Make other holders of this company's storage lock wait until the
        transaction ends."""
        ...

    def list_jobs(self, company_id: uuid.UUID, *, stuck: bool, failed: bool,
                  stale_after: timedelta, limit: int
                  ) -> List[Tuple[Document, datetime, int]]:
        """The company's not-discarded documents that are ``stuck`` (the stale
        sweep's rule) and / or ``failed``, longest idle first, each with its
        ``updated_at`` and idle seconds."""
        ...

    def extraction_wait(self, document_ids: Collection[uuid.UUID], *,
                        stale_after: timedelta) -> Dict[uuid.UUID, int]:
        """For each of these documents still ``queued`` / ``processing`` (and
        not discarded): seconds until it counts as stale under
        ``stale_after``, 0 once it does. Other documents are left out. One
        query."""
        ...

    # --- extraction job (plan 0007) ----------------------------------------
    def claim_extraction(self, document_id: uuid.UUID, *,
                         company_id: uuid.UUID) -> Optional[int]:
        """Atomically move the company's ``queued`` (not discarded) document to
        ``processing`` and count the attempt. Returns the attempt number, or
        None if there was nothing to claim."""
        ...

    def settle_extraction(self, document_id: uuid.UUID, *, attempt: int,
                          status: str,
                          extraction_json: Optional[dict] = None,
                          identity: Optional[Tuple[str, str]] = None) -> bool:
        """End the claim numbered ``attempt``. False (nothing written) if the
        document is no longer ``processing`` under that claim, or has been
        discarded meanwhile. A None
        ``extraction_json`` leaves the stored reading alone; otherwise
        ``identity`` (party GSTIN, invoice number) is written with it, None
        clearing both."""
        ...

    def lock_stale_extractions(self, company_id: uuid.UUID, *,
                               idle_for: timedelta) -> List[Document]:
        """The company's ``queued`` / ``processing`` documents untouched for
        ``idle_for`` (discarded ones excepted), row-locked; rows another
        transaction holds are skipped."""
        ...

    def reset_extraction(self, document_id: uuid.UUID, *, status: str,
                         extraction_json: Optional[dict] = None) -> None:
        """Set a row returned by ``lock_stale_extractions``, restarting its
        idle clock even if the status does not change."""
        ...

    def replace_original(self, document_id: uuid.UUID, *, expected_ref: str,
                         new_ref: str, content_type: str,
                         byte_size: int) -> int:
        """Compare-and-set the stored original (plan 0021 BE6): point the row
        at ``new_ref`` and update ``content_type`` / ``byte_size`` only if
        ``storage_ref`` still equals ``expected_ref``. ``content_sha256``,
        ``status`` and the reading are untouched, and so is ``updated_at``.
        Returns the affected row count (0 = lost the race)."""
        ...
