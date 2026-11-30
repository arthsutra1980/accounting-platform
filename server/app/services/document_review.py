"""Saving a human-reviewed reading (plan 0005, D1.0.3).

The reviewed reading in ``documents.extraction_json`` is what the bridge uses.
A reviewer supplies *printed facts* only; they are laid over the stored invoice
at the same position and the deterministic ``recompute`` re-derives everything
else, journal included (P4). Must run under ``use_company``. ORM-free (P3).
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import List, Mapping, Sequence

from app.domain import document_status
from app.domain.config import STATE_CODES
from app.ports import dto
from app.ports.document_repo import DocumentRepo
from app.services.extraction import (extraction_payload, flag_duplicates,
                                     flag_stock_conflicts, recompute)
from shared.models import Invoice

# The whole editable surface. Anything else on an Invoice is either provenance
# (kept from the stored reading) or derived (recomputed).
EDITABLE_FIELDS = frozenset({
    "direction", "party_name", "party_gstin", "party_state_code",
    "party_state", "party_address", "party_pincode",
    "party_registration_type", "invoice_number", "invoice_date",
    "place_of_supply", "place_of_supply_code", "items", "taxable_total",
    "invoice_total",
})


class ReviewRejected(ValueError):
    """The submitted reading cannot be applied to this document."""


def _display_date(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d-%b-%Y")
    except ValueError:
        return ""


def _apply(stored: Invoice, edit: Mapping) -> Invoice:
    changes = {k: v for k, v in edit.items() if k in EDITABLE_FIELDS}
    merged = Invoice.model_validate({**stored.model_dump(), **changes})
    if merged.invoice_date != stored.invoice_date:
        merged.invoice_date_display = _display_date(merged.invoice_date)

    pos_edited = any(
        getattr(merged, f) != getattr(stored, f)
        for f in ("place_of_supply", "place_of_supply_code"))
    if pos_edited:
        # keep the code/name pair consistent when only the code was corrected
        if (merged.place_of_supply_code != stored.place_of_supply_code
                and merged.place_of_supply == stored.place_of_supply):
            merged.place_of_supply = STATE_CODES.get(
                merged.place_of_supply_code, "")
    elif any(a.field == "place_of_supply" for a in stored.assumptions):
        # It was inferred from the parties, which may just have been corrected:
        # blank it so classify infers it again.
        merged.place_of_supply = merged.place_of_supply_code = ""
    return recompute(merged)


def save_reviewed_extraction(docs: DocumentRepo, document_id: uuid.UUID,
                             edits: Sequence[Mapping]) -> dto.Document:
    """Apply one edit per stored invoice, in order, and persist the result.

    The count must match: invoices cannot be added, removed or (by omission)
    shifted, because position is what ties an invoice to its draft voucher.

    Raises ``LookupError`` (not visible), ``document_status.InvalidTransition``
    or ``ReviewRejected``.
    """
    # Locked so a concurrent bridge cannot have its status written over.
    document = docs.get_for_update(document_id)
    if document is None:
        raise LookupError(f"document {document_id} not found")
    if document.kind != "invoice":
        raise ReviewRejected(
            f"a {document.kind!r} document is not reviewed for bridging")
    if document.discarded_at is not None:
        raise document_status.InvalidTransition(
            "a discarded document cannot be reviewed")
    status = document_status.after_review(document.status)
    stored = (document.extraction_json or {}).get("invoices") or []
    if len(edits) != len(stored):
        raise ReviewRejected(
            f"expected {len(stored)} invoices (one per stored invoice, in the "
            f"same order), got {len(edits)}")
    reviewed: List[Invoice] = [
        _apply(Invoice.model_validate(old), edit)
        for old, edit in zip(stored, edits)]
    flag_duplicates(reviewed)
    flag_stock_conflicts(reviewed)
    return docs.update_extraction(
        document_id, extraction_json=extraction_payload(reviewed),
        status=status)
