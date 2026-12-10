"""Cancellation + reversal of a posted voucher (Phase C3.3–C3.4, ADR-0025 #5).

**No silent edits** — a posted voucher is never changed. Both corrections post a
**contra** journal through the ordinary posting engine (``services.posting``), so
the immutable journal, the balance invariant, gapless numbering and the period
lock all still apply; the contra is just a new balanced voucher whose lines are
the original's with debit/credit swapped. Two policies:

  * **Cancellation (C3.3)** — the voucher should never have existed. Posts an
    exact **same-dated** contra (net ledger effect = 0), flips the original to
    ``cancelled`` and links ``cancelled_by_voucher_id``. The original's number is
    retained + flagged (never reused). Allowed only while the original's period
    is open (the same-dated contra's post enforces it).

  * **Reversal (C3.4)** — a legitimate later unwinding. Creates a **new reversal
    voucher** (its own gapless number) with the contra lines dated the
    **reversal date**; the original stays ``posted`` and the two are cross-linked
    (``reverses_voucher_id`` on the reversal, ``reversal_voucher_id`` on the
    original).

Orchestrates ports only (ORM-free, P3); runs in the caller's one transaction.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date as date_t
from datetime import datetime
from typing import List, Optional

from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.financial_period_repo import FinancialPeriodRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.numbering_repo import NumberingRepo
from app.ports.stock_repo import ItemLineInput, StockRepo
from app.ports.voucher_repo import DraftLineInput, VoucherRepo
from app.ports.voucher_type_repo import VoucherTypeRepo
from app.services import audit as _audit
from app.services import notes as notes_service
from app.services import posting, vouchers


class CorrectionError(ValueError):
    """A voucher cannot be cancelled/reversed (not posted, already corrected, or
    no ``reason`` was given — a posted-voucher correction requires one, C4.3)."""


def _require_reason(reason: Optional[str]) -> str:
    """A posted-voucher correction must carry a reason (ADR-0025 #6 audit trail /
    maker-checker). Raises ``CorrectionError`` on a missing/blank one."""
    if reason is None or not reason.strip():
        raise CorrectionError(
            "a reason is required to cancel or reverse a posted voucher "
            "(the audit trail records it)")
    return reason.strip()


@dataclass(frozen=True)
class PostingPorts:
    """The port bundle the posting engine needs, passed through by the
    cancel/reverse flows (they post the contra via ``services.posting``)."""

    voucher_repo: VoucherRepo
    numbering_repo: NumberingRepo
    entry_repo: LedgerEntryRepo
    voucher_type_repo: VoucherTypeRepo
    ledger_repo: LedgerRepo
    financial_year_repo: FinancialYearRepo
    period_repo: FinancialPeriodRepo
    # Plan 0012: the stock journal. Required to post (or correct) a voucher
    # with item lines — the engine refuses rather than silently skipping.
    stock_repo: Optional[StockRepo] = None

    def as_kwargs(self) -> dict:
        return dict(
            voucher_repo=self.voucher_repo, numbering_repo=self.numbering_repo,
            entry_repo=self.entry_repo, voucher_type_repo=self.voucher_type_repo,
            ledger_repo=self.ledger_repo,
            financial_year_repo=self.financial_year_repo,
            period_repo=self.period_repo, stock_repo=self.stock_repo)


def _contra_lines(source: dto.Voucher) -> List[DraftLineInput]:
    """The original's lines with debit/credit swapped (the contra journal). Each
    line keeps its ledger + bill/cost-centre seams; the swap nets the pair to 0
    (cancellation) or unwinds the balance (reversal)."""
    return [
        DraftLineInput(
            ledger_id=ln.ledger_id, debit=ln.credit, credit=ln.debit,
            narration=ln.narration, bill_ref=ln.bill_ref,
            bill_type=ln.bill_type, cost_centre_id=ln.cost_centre_id)
        for ln in source.lines]


def contra_items(source: dto.Voucher) -> List[ItemLineInput]:
    """The original's item lines copied as contra lines (plan 0012): same item,
    qty, unit, rate, value, GST rate; ``is_contra`` and a pointer to the line
    they undo. Posting writes each as the exact negation of that line's row."""
    return [
        ItemLineInput(
            stock_item_id=x.stock_item_id, qty=x.qty, unit=x.unit, rate=x.rate,
            value=x.value, gst_rate=x.gst_rate, cess_rate=x.cess_rate,
            is_contra=True, offsets_item_line_id=x.id)
        for x in source.items]


def _load_posted(voucher_repo: VoucherRepo,
                 voucher_id: uuid.UUID) -> dto.Voucher:
    original = voucher_repo.get(voucher_id)
    if original is None:
        raise LookupError(f"voucher {voucher_id} not found")
    if original.status != "posted":
        raise CorrectionError(
            f"voucher {voucher_id} is {original.status!r}; only a posted "
            f"voucher can be cancelled/reversed (a draft is edited/deleted, a "
            f"cancelled/reversed one is already corrected)")
    return original


def _refuse_live_notes(original: dto.Voucher, ports: PostingPorts) -> None:
    """Plan 0018 B-C4: an invoice with a live credit/debit note cannot be
    cancelled or reversed until the note is (cancelling/reversing a note frees
    its amounts)."""
    try:
        notes_service.refuse_if_live_notes(original, ports.voucher_repo)
    except notes_service.NoteRefused as exc:
        raise CorrectionError(str(exc)) from exc


def cancel_voucher(*, ports: PostingPorts, voucher_id: uuid.UUID,
                   reason: Optional[str] = None,
                   posted_by: Optional[uuid.UUID] = None,
                   posted_at: Optional[datetime] = None,
                   narration: Optional[str] = None,
                   audit_repo: Optional[AuditLogRepo] = None) -> dto.Voucher:
    """Cancel a posted voucher (C3.3): post a same-dated contra, flip the
    original to ``cancelled``, link it. Returns the refreshed original.

    ``reason`` is required (C4.3) — a posted-voucher correction is audited. When
    ``audit_repo`` is given, one ``voucher.cancel`` row is written (the internal
    contra post is NOT separately audited, so the action leaves exactly one row).

    Raises ``CorrectionError`` (not posted / already reversed / no reason) /
    ``posting.PeriodLocked`` (the original's month is locked). On any refusal the
    caller must roll the transaction back; nothing then changes."""
    reason = _require_reason(reason)
    original = _load_posted(ports.voucher_repo, voucher_id)
    if original.reversal_voucher_id is not None:
        raise CorrectionError(
            f"voucher {voucher_id} has been reversed by "
            f"{original.reversal_voucher_id}; it cannot also be cancelled")
    _refuse_live_notes(original, ports)

    contra = vouchers.create_draft(
        ports.voucher_repo, org_id=original.org_id,
        company_id=original.company_id, fy_id=original.fy_id,
        voucher_type_id=original.voucher_type_id, date=original.date,
        lines=_contra_lines(original),
        items=contra_items(original), stock_repo=ports.stock_repo,
        ledger_repo=ports.ledger_repo,
        financial_year_repo=ports.financial_year_repo,
        voucher_type_repo=ports.voucher_type_repo,
        narration=narration or f"Cancellation of voucher {original.number}",
        created_by=posted_by)
    # Claim the original BEFORE posting, in the same lock order as
    # reverse_voucher (voucher row, then number series) so the two cannot
    # deadlock. The checks above are only fast refusals.
    claimed = ports.voucher_repo.mark_cancelled(
        original.id, cancelled_by_voucher_id=contra.id)
    if claimed == 0:
        # A concurrent cancellation or reversal got there first.
        raise CorrectionError(
            f"voucher {voucher_id} is already cancelled or reversed; "
            f"cancellation aborted")
    # Same-dated contra → its post enforces "original's period must be open".
    # No audit_repo: the cancel action records the single audit row below.
    posting.post_voucher(voucher_id=contra.id, posted_by=posted_by,
                         posted_at=posted_at, **ports.as_kwargs())
    refreshed = ports.voucher_repo.get(original.id)
    assert refreshed is not None
    if audit_repo is not None:
        audit_repo.record(
            org_id=original.org_id, company_id=original.company_id,
            actor_user_id=posted_by, entity_type=_audit.ENTITY_VOUCHER,
            entity_id=original.id, action=_audit.ACTION_CANCEL,
            before=_audit.voucher_snapshot(original),
            after=_audit.voucher_snapshot(refreshed), reason=reason)
    return refreshed


def reverse_voucher(*, ports: PostingPorts, voucher_id: uuid.UUID,
                    reversal_date: date_t, reason: Optional[str] = None,
                    posted_by: Optional[uuid.UUID] = None,
                    posted_at: Optional[datetime] = None,
                    narration: Optional[str] = None,
                    audit_repo: Optional[AuditLogRepo] = None) -> dto.Voucher:
    """Reverse a posted voucher as of ``reversal_date`` (C3.4): post a NEW
    reversal voucher (own number) with the contra lines dated the reversal date,
    cross-link it, and leave the original ``posted``. Returns the reversal
    voucher.

    ``reason`` is required (C4.3). When ``audit_repo`` is given, one
    ``voucher.reverse`` row is written against the original (the internal
    reversal post is NOT separately audited).

    ``reversal_date`` must fall within the original's financial year (the
    reversal shares the original's ``fy_id``); the post resolves/locks that FY's
    period. Raises ``CorrectionError`` (not posted / no reason / already
    reversed, including by a concurrent call) / ``posting.PeriodLocked``."""
    reason = _require_reason(reason)
    original = _load_posted(ports.voucher_repo, voucher_id)
    if original.reversal_voucher_id is not None:
        raise CorrectionError(
            f"voucher {voucher_id} is already reversed by "
            f"{original.reversal_voucher_id}")
    _refuse_live_notes(original, ports)

    reversal = vouchers.create_draft(
        ports.voucher_repo, org_id=original.org_id,
        company_id=original.company_id, fy_id=original.fy_id,
        voucher_type_id=original.voucher_type_id, date=reversal_date,
        lines=_contra_lines(original),
        items=contra_items(original), stock_repo=ports.stock_repo,
        ledger_repo=ports.ledger_repo,
        financial_year_repo=ports.financial_year_repo,
        voucher_type_repo=ports.voucher_type_repo,
        narration=narration or f"Reversal of voucher {original.number}",
        created_by=posted_by)
    # Claim the original's reversal slot BEFORE posting: the check above is only
    # a fast refusal, this guarded UPDATE is what stops a concurrent double
    # reversal. The original stays 'posted' (it was a valid transaction).
    if not ports.voucher_repo.claim_reversal(
            original.id, reversal_voucher_id=reversal.id):
        raise CorrectionError(
            f"voucher {voucher_id} is already reversed or no longer posted; "
            f"reversal aborted")
    ports.voucher_repo.set_reverses_link(reversal.id, original.id)
    # No audit_repo: the reverse action records the single audit row below.
    posting.post_voucher(voucher_id=reversal.id, posted_by=posted_by,
                         posted_at=posted_at, **ports.as_kwargs())
    refreshed = ports.voucher_repo.get(reversal.id)
    assert refreshed is not None
    if audit_repo is not None:
        after = ports.voucher_repo.get(original.id)
        assert after is not None
        audit_repo.record(
            org_id=original.org_id, company_id=original.company_id,
            actor_user_id=posted_by, entity_type=_audit.ENTITY_VOUCHER,
            entity_id=original.id, action=_audit.ACTION_REVERSE,
            before=_audit.voucher_snapshot(original),
            after=_audit.voucher_snapshot(after), reason=reason)
    return refreshed
