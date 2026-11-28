"""Draft voucher CRUD + balance (Phase C1.2–C1.4).

The mutable-draft tier of the two-tier ledger (ADR-0020). A draft is captured and
edited freely; **it writes NO ``ledger_entries``** (that immutable tier is POST,
C2) and must be excluded from any balance query — so a draft has an impact on the
books only once posted. This service orchestrates the ``VoucherRepo`` port and
stays ORM-free (P3); all money routes through the one rounding helper
(``app.domain.money``, ROUND_HALF_UP 2dp — ADR-0021).

Line rule (ADR-0020 §3, C1.3): **exactly one of debit/credit is non-zero** per
line. This service rejects a both-or-neither line up front with a friendly error;
the ``ck_voucher_lines_dr_xor_cr`` CHECK on the table is the structural backstop.

The draft balance (C1.4) is ``SUM(debit) - SUM(credit)`` in ``Decimal`` — 0 for a
balanced draft, the signed delta otherwise. It is **computed, not enforced** here:
balancing is a POST-time invariant (C2.4), not a draft constraint.
"""
from __future__ import annotations

import uuid
from datetime import date as date_t
from decimal import Decimal
from typing import List, Optional

from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.voucher_repo import DraftLineInput, VoucherRepo


class VoucherValidationError(ValueError):
    """A draft's lines are malformed (empty, or a both/neither-zero line)."""


class VoucherNotDraft(ValueError):
    """An edit/delete was attempted on a voucher that is no longer a ``draft``
    (posted vouchers are immutable — corrections go through cancel/reverse, C3)."""


def _prepare_lines(lines: List[DraftLineInput]) -> List[DraftLineInput]:
    """Quantize every amount to money scale and enforce the Dr-XOR-Cr rule.

    Returns fresh ``DraftLineInput`` with ``Decimal`` debit/credit. Raises
    ``VoucherValidationError`` on an empty list or a line where both or neither
    of debit/credit is non-zero. (A ``float`` amount is refused by
    ``quantize_money`` itself — ADR-0021.)
    """
    if not lines:
        raise VoucherValidationError("a voucher must have at least one line")
    prepared: List[DraftLineInput] = []
    for i, ln in enumerate(lines, start=1):
        debit = quantize_money(ln.debit if ln.debit is not None else ZERO)
        credit = quantize_money(ln.credit if ln.credit is not None else ZERO)
        if (debit != ZERO) == (credit != ZERO):
            raise VoucherValidationError(
                f"line {i}: exactly one of debit/credit must be non-zero "
                f"(got debit={debit}, credit={credit})")
        if debit < ZERO or credit < ZERO:
            raise VoucherValidationError(
                f"line {i}: amounts must be non-negative")
        prepared.append(DraftLineInput(
            ledger_id=ln.ledger_id, debit=debit, credit=credit,
            narration=ln.narration, bill_ref=ln.bill_ref,
            bill_type=ln.bill_type, cost_centre_id=ln.cost_centre_id))
    return prepared


def create_draft(repo: VoucherRepo, *, org_id: uuid.UUID, company_id: uuid.UUID,
                 fy_id: uuid.UUID, voucher_type_id: uuid.UUID, date: date_t,
                 lines: List[DraftLineInput], narration: Optional[str] = None,
                 source: str = "manual",
                 source_document_id: Optional[uuid.UUID] = None,
                 created_by: Optional[uuid.UUID] = None) -> dto.Voucher:
    """Create a ``draft`` voucher (number NULL, no ledger impact) with validated,
    quantized lines. Raises ``VoucherValidationError`` for bad lines; propagates
    ``DuplicateVoucherSource`` on the extraction idempotency-key clash."""
    prepared = _prepare_lines(lines)
    return repo.create_draft(
        org_id=org_id, company_id=company_id, fy_id=fy_id,
        voucher_type_id=voucher_type_id, date=date, lines=prepared,
        narration=narration, source=source,
        source_document_id=source_document_id, created_by=created_by)


def edit_draft(repo: VoucherRepo, voucher_id: uuid.UUID, *,
               date: Optional[date_t] = None, narration: Optional[str] = None,
               lines: Optional[List[DraftLineInput]] = None) -> dto.Voucher:
    """Edit a draft's header and/or replace its lines. Refuses a non-draft
    (``VoucherNotDraft``); unknown id raises ``LookupError``."""
    v = repo.get(voucher_id)
    if v is None:
        raise LookupError(f"voucher {voucher_id} not found")
    if v.status != "draft":
        raise VoucherNotDraft(
            f"voucher {voucher_id} is {v.status!r}, not a draft; posted vouchers "
            f"are corrected by cancel/reverse, never edited")
    if date is not None or narration is not None:
        repo.update_header(voucher_id, date=date, narration=narration)
    if lines is not None:
        repo.replace_lines(voucher_id, _prepare_lines(lines))
    updated = repo.get(voucher_id)
    assert updated is not None  # just mutated it in this transaction
    return updated


def delete_draft(repo: VoucherRepo, voucher_id: uuid.UUID) -> None:
    """Delete a draft; its lines cascade. Refuses a non-draft
    (``VoucherNotDraft``); unknown id raises ``LookupError``."""
    v = repo.get(voucher_id)
    if v is None:
        raise LookupError(f"voucher {voucher_id} not found")
    if v.status != "draft":
        raise VoucherNotDraft(
            f"voucher {voucher_id} is {v.status!r}, not a draft; a posted "
            f"voucher cannot be deleted (cancel/reverse instead)")
    repo.delete(voucher_id)


def draft_balance(repo: VoucherRepo, voucher_id: uuid.UUID) -> Decimal:
    """``SUM(debit) - SUM(credit)`` over a voucher's lines, in ``Decimal`` (C1.4).

    0 (``ZERO``) for a balanced voucher, the signed delta otherwise. Computed, not
    enforced — the balance invariant is checked at POST (C2). Unknown id raises
    ``LookupError``.
    """
    v = repo.get(voucher_id)
    if v is None:
        raise LookupError(f"voucher {voucher_id} not found")
    total_debit = sum((ln.debit for ln in v.lines), ZERO)
    total_credit = sum((ln.credit for ln in v.lines), ZERO)
    return quantize_money(total_debit - total_credit)
