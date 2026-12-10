"""Port: vouchers + their draft lines (Phase C1).

Tenant-data under RLS. A voucher is created as a ``draft`` with mutable
``voucher_lines`` and NO ledger impact (ADR-0020 — the immutable ``ledger_entries``
tier is written only at POST, C2). This port covers the draft tier: create / edit
/ delete a draft with lines, look one up (by id or by its extraction
source-document key), and sum its lines.

Money crosses this port as ``Decimal`` (ADR-0021) — the service quantizes via
``app.domain.money`` before handing lines here; the adapter persists them to the
``NUMERIC(18,2)`` columns and the DB CHECK (exactly one of debit/credit non-zero)
is the structural backstop.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Collection, Dict, List, Optional, Protocol, Sequence

from .dto import Voucher

_ZERO = Decimal("0.00")


class DuplicateVoucherSource(ValueError):
    """A draft already exists for this ``(company, source, source_document_id,
    source_item_key, voucher_type)`` — the extraction idempotency key (ADR-0025
    #4). Callers catch this to return the existing draft rather than create a
    duplicate."""


@dataclass(frozen=True)
class DraftLineInput:
    """One draft line as handed to the repo (already Decimal-quantized by the
    service). ``line_no`` is assigned by the adapter from the list order, so the
    caller just supplies the lines in the order they should appear."""

    ledger_id: uuid.UUID
    debit: Decimal = _ZERO
    credit: Decimal = _ZERO
    narration: Optional[str] = None
    bill_ref: Optional[str] = None
    bill_type: Optional[str] = None
    cost_centre_id: Optional[uuid.UUID] = None


@dataclass(frozen=True)
class GstDetailInput:
    """The GST identity + detail lines of a sales/purchase voucher (plan 0018).
    ``lines`` are objects with the ``dto.VoucherGstLine`` attributes (the pure
    ``domain.gst_detail.GstLine`` qualifies); ``None`` leaves the lines alone."""

    party_invoice_no: Optional[str] = None
    party_invoice_date: Optional[date] = None
    external_invoice_no: Optional[str] = None
    place_of_supply: Optional[str] = None
    party_gstin: Optional[str] = None
    gst_detail_status: Optional[str] = None
    lines: Optional[Sequence[Any]] = None
    # plan 0018 B: a credit/debit note's link and reason (written once, at
    # ``create_draft``; ``set_gst_detail`` never touches them)
    against_voucher_id: Optional[uuid.UUID] = None
    original_invoice_no: Optional[str] = None
    original_invoice_date: Optional[date] = None
    note_reason: Optional[str] = None
    # plan 0018 E-C1: inward reverse charge (written at ``create_draft``; at
    # ``set_gst_detail`` only when not None — a raw-line draft that posts RCM
    # heads)
    reverse_charge: Optional[bool] = None


class VoucherRepo(Protocol):
    def get(self, voucher_id: uuid.UUID) -> Optional[Voucher]:
        """The voucher with its lines (ordered by ``line_no``), or None."""
        ...

    def find_by_source_document(
        self, *, company_id: uuid.UUID, source: str,
        source_document_id: uuid.UUID, source_item_key: int,
        voucher_type_id: uuid.UUID) -> Optional[Voucher]:
        """The existing voucher for this extraction idempotency key, if any."""
        ...

    def list_for_source_document(
        self, *, company_id: uuid.UUID,
        source_document_id: uuid.UUID) -> List[Voucher]:
        """Every voucher made from a document, ordered by ``source_item_key``."""
        ...

    def list_for_source_documents(
        self, *, company_id: uuid.UUID,
        source_document_ids: Collection[uuid.UUID]) -> List[Voucher]:
        """``list_for_source_document`` for several documents at once."""
        ...

    def list_for_company(self, company_id: uuid.UUID,
                         status: Optional[str] = None,
                         invoice_no: Optional[str] = None) -> List[Voucher]:
        """The company's vouchers; ``invoice_no`` keeps those whose shown
        invoice no. (purchase: the supplier's; sales: external, else ours)
        contains it after ``normalise_invoice_no`` (plan 0018 A-C5)."""
        ...

    def set_gst_detail(self, voucher_id: uuid.UUID, gst: GstDetailInput, *,
                       replace_lines: bool = False) -> Voucher:
        """Write the GST identity columns (all of them, as given) and, with
        ``replace_lines``, swap the voucher's GST lines. Draft-tier writes (the
        DB refuses to change a posted voucher's lines)."""
        ...

    def find_posted_purchase_by_invoice(
            self, *, company_id: uuid.UUID, fy_id: uuid.UUID, party_gstin: str,
            invoice_no_normalised: str,
            exclude_id: Optional[uuid.UUID] = None) -> Optional[Voucher]:
        """A posted, not cancelled, not reversed purchase of the same supplier
        GSTIN whose invoice no. normalises to ``invoice_no_normalised``."""
        ...

    def notes_against(self, voucher_id: uuid.UUID) -> List[Voucher]:
        """Every credit/debit note whose ``against_voucher_id`` is this
        voucher (any status), oldest first."""
        ...

    def list_gst_period(self, company_id: uuid.UUID, *, date_from: date,
                        date_to: date,
                        natures: Collection[str]) -> List[Voucher]:
        """Every non-draft voucher of the given type natures dated in
        ``[date_from, date_to]`` (posted, cancelled, cancel contras and
        reversal vouchers included), with lines, GST lines and item lines —
        the GST returns' read (plan 0018 C3)."""
        ...

    def get_many(self, voucher_ids: Collection[uuid.UUID]
                 ) -> Dict[uuid.UUID, Voucher]:
        """The vouchers with these ids that the company can see, by id."""
        ...

    def lock_row(self, voucher_id: uuid.UUID) -> Optional[Voucher]:
        """``SELECT … FOR UPDATE`` of the voucher row (serialises note posts
        against an invoice with its cancel/reverse); the fresh voucher, or
        None."""
        ...

    def has_posted(self, company_id: uuid.UUID) -> bool:
        """Whether any voucher of the company is (or was) posted."""
        ...

    def create_draft(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                     fy_id: uuid.UUID, voucher_type_id: uuid.UUID,
                     date: date, lines: List[DraftLineInput],
                     narration: Optional[str] = None, source: str = "manual",
                     source_document_id: Optional[uuid.UUID] = None,
                     source_item_key: Optional[int] = None,
                     created_by: Optional[uuid.UUID] = None,
                     items: Optional[list] = None,
                     gst: Optional[GstDetailInput] = None) -> Voucher:
        """Insert a ``draft`` voucher (number NULL, no ledger impact) + its lines
        (+ its stock item lines, ``ItemLineInput``, plan 0012).
        Raises ``DuplicateVoucherSource`` on the idempotency-key clash."""
        ...

    def replace_lines(self, voucher_id: uuid.UUID,
                      lines: List[DraftLineInput]) -> Voucher:
        """Swap all of a draft's lines for ``lines`` (re-numbered from 1)."""
        ...

    def update_header(self, voucher_id: uuid.UUID, *,
                      date: Optional[date] = None,
                      narration: Optional[str] = None) -> Voucher:
        """Edit a draft's header fields (date / narration)."""
        ...

    def delete(self, voucher_id: uuid.UUID) -> bool:
        """Delete a voucher; its lines cascade. Returns False if it did not
        exist."""
        ...

    def mark_posted(self, voucher_id: uuid.UUID, *,
                    posted_by: Optional[uuid.UUID],
                    posted_at: datetime) -> int:
        """The guarded one-way draft→posted transition (ADR-0025 #4):
        ``UPDATE vouchers SET status='posted', posted_by, posted_at
        WHERE id=? AND status='draft'``. Returns the affected row count — **1**
        if this call claimed the voucher, **0** if it was already posted or not a
        draft (the idempotency / concurrency guard). The row lock it takes
        serialises concurrent posts of the same voucher."""
        ...

    def set_number(self, voucher_id: uuid.UUID, number: str) -> None:
        """Stamp the gapless voucher number assigned at post (C2.2), inside the
        posting transaction. Only called after ``mark_posted`` claimed the
        voucher."""
        ...

    def mark_cancelled(self, voucher_id: uuid.UUID, *,
                       cancelled_by_voucher_id: uuid.UUID) -> int:
        """The guarded ``posted → cancelled`` transition (ADR-0025 #5, C3.3):
        ``UPDATE vouchers SET status='cancelled', cancelled_by_voucher_id=?
        WHERE id=? AND status='posted' AND reversal_voucher_id IS NULL``.
        Returns the affected row count — **1** if this call cancelled the
        voucher, **0** if it was not ``posted`` or has been reversed (so a draft
        / already-cancelled / reversed voucher is never cancelled). The number is
        retained (never cleared) — flagged cancelled, not reused."""
        ...

    def set_reverses_link(self, voucher_id: uuid.UUID,
                          reverses_voucher_id: uuid.UUID) -> None:
        """On a reversal voucher: record which posted voucher it reverses
        (ADR-0025 #5, C3.4)."""
        ...

    def claim_reversal(self, voucher_id: uuid.UUID, *,
                       reversal_voucher_id: uuid.UUID) -> bool:
        """Atomically claim the original's one reversal slot (D3.0):
        ``UPDATE vouchers SET reversal_voucher_id=? WHERE id=? AND
        status='posted' AND reversal_voucher_id IS NULL``. The original stays
        ``posted`` (ADR-0025 #5). Returns **True** if this call claimed it,
        **False** if it is already reversed or not ``posted``. The row lock it
        takes serialises concurrent reversals of one voucher."""
        ...
