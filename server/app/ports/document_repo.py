"""Port: documents (the first tenant-data table — ADR-0018).

Every method operates under the request's RLS context (set by
``tenant_context``): reads and writes are already scoped to the active org +
company by Postgres, so the adapter does not re-filter by tenant. ``org_id`` /
``company_id`` are still passed on create so the row is written for the active
tenant (and the RLS ``WITH CHECK`` is satisfied).
"""
from __future__ import annotations

from typing import Collection, List, Optional, Protocol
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
        counting ``failed`` ones. First locks (company, hash) until the
        transaction ends, so two uploads of one file cannot both find nothing.
        Never matches another company's row."""
        ...

    def list_for_company(self, company_id: uuid.UUID) -> List[Document]:
        """Documents for a company (RLS already scopes to the active company)."""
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
                          extraction_json: Optional[dict],
                          status: str) -> Document: ...

    def transition_status(self, document_id: uuid.UUID, *, status: str,
                          allowed_from: Collection[str]) -> int:
        """``UPDATE ... SET status WHERE id AND status IN allowed_from``.
        Returns the affected row count (0 = left as it was)."""
        ...
