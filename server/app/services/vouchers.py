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

from app.domain import coa, periods
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.document_repo import DocumentRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.stock_repo import ItemLineInput, StockRepo
from app.ports.voucher_repo import DraftLineInput, GstDetailInput, VoucherRepo
from app.ports.voucher_type_repo import VoucherTypeRepo


class VoucherValidationError(ValueError):
    """A draft's lines are malformed (empty, or a both/neither-zero line)."""


class VoucherNotDraft(ValueError):
    """An edit/delete was attempted on a voucher that is no longer a ``draft``
    (posted vouchers are immutable — corrections go through cancel/reverse, C3)."""


class CrossCompanyReference(VoucherValidationError):
    """A draft references a master — financial year, voucher type or a line's
    ledger — that does not belong to this company.

    Postgres FOREIGN KEY checks bypass row-level security, so a foreign master id
    could otherwise be *stored* on a draft even though the caller cannot read that
    row (the posting path already refuses to post it — see ``posting._validate``).
    We close the gap at the draft tier too: every referenced master is looked up
    under RLS and must resolve to a row of this company, so a cross-tenant id is
    rejected at save time. Subclasses ``VoucherValidationError`` so existing
    callers still catch it; the API maps it to 404 (the reference is not visible
    to this tenant), matching the id-addressed routes."""


STOCK_IN_HAND_REFUSED = "Stock-in-Hand is set from stock items"


class StockInHandLine(VoucherValidationError):
    """A non-opening voucher names the ``STOCK_IN_HAND`` ledger (plan 0012:
    only opening vouchers may carry it; its value comes from stock items)."""


class DateOutsideFinancialYear(VoucherValidationError):
    """The voucher date is not within its financial year's date range."""


def _require_date_in_fy(entry_date: date_t, fy: dto.FinancialYear) -> None:
    if not periods.date_in_range(fy.start_date, fy.end_date, entry_date):
        raise DateOutsideFinancialYear(
            f"date {entry_date.isoformat()} is outside financial year "
            f"{fy.label} ({fy.start_date.isoformat()} to "
            f"{fy.end_date.isoformat()})")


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


def _require_same_company(kind: str, obj_id: uuid.UUID, obj,
                          company_id: uuid.UUID) -> None:
    """Refuse a master reference whose row is absent (RLS-hidden or truly
    missing) or owned by another company. ``obj`` is the looked-up DTO or None."""
    if obj is None or obj.company_id != company_id:
        raise CrossCompanyReference(
            f"{kind} {obj_id} is not a valid {kind} of this company")


def _validate_line_ledgers(lines: List[DraftLineInput], company_id: uuid.UUID,
                           ledger_repo: LedgerRepo) -> None:
    """Every line's ledger must be a ledger of ``company_id`` (ADR-0020 draft
    tier). Mirrors the posting-path ``InvalidLedgerReference`` check so a draft
    can never be *stored* against a cross-tenant ledger."""
    for i, ln in enumerate(lines, start=1):
        _require_same_company("ledger", ln.ledger_id,
                              ledger_repo.get(ln.ledger_id), company_id)


def _refuse_stock_in_hand(lines: List[DraftLineInput], company_id: uuid.UUID,
                          ledger_repo: LedgerRepo,
                          vtype: Optional[dto.VoucherType]) -> None:
    """Plan 0012: only an ``opening_balance`` voucher may carry STOCK_IN_HAND."""
    if vtype is not None and vtype.nature == coa.VT_OPENING_BALANCE:
        return
    sih = ledger_repo.find_by_code(company_id, coa.CODE_STOCK_IN_HAND)
    if sih is not None and any(ln.ledger_id == sih.id for ln in lines):
        raise StockInHandLine(STOCK_IN_HAND_REFUSED)


def _validate_items(items: List[ItemLineInput], company_id: uuid.UUID,
                    stock_repo: Optional[StockRepo]) -> None:
    """Every item line names an item of this company (looked up under RLS —
    the composite FK is the structural backstop)."""
    if not items:
        return
    if stock_repo is None:
        raise VoucherValidationError(
            "item lines need the stock repository (programming error)")
    found = stock_repo.get_items([x.stock_item_id for x in items])
    for x in items:
        _require_same_company("stock item", x.stock_item_id,
                              found.get(x.stock_item_id), company_id)


def create_draft(repo: VoucherRepo, *, org_id: uuid.UUID, company_id: uuid.UUID,
                 fy_id: uuid.UUID, voucher_type_id: uuid.UUID, date: date_t,
                 lines: List[DraftLineInput],
                 ledger_repo: Optional[LedgerRepo] = None,
                 financial_year_repo: Optional[FinancialYearRepo] = None,
                 voucher_type_repo: Optional[VoucherTypeRepo] = None,
                 document_repo: Optional[DocumentRepo] = None,
                 narration: Optional[str] = None,
                 source: str = "manual",
                 source_document_id: Optional[uuid.UUID] = None,
                 source_item_key: Optional[int] = None,
                 created_by: Optional[uuid.UUID] = None,
                 items: Optional[List[ItemLineInput]] = None,
                 stock_repo: Optional[StockRepo] = None,
                 gst: Optional[GstDetailInput] = None) -> dto.Voucher:
    """Create a ``draft`` voucher (number NULL, no ledger impact) with validated,
    quantized lines. Raises ``VoucherValidationError`` for bad lines,
    ``CrossCompanyReference`` if a supplied master reference does not belong to
    ``company_id``, ``DateOutsideFinancialYear`` if ``date`` is not within the
    financial year's range (checked when ``financial_year_repo`` is given);
    propagates ``DuplicateVoucherSource`` on the extraction idempotency-key
    clash. ``source_item_key`` is required for ``source='extraction'`` and
    forbidden otherwise.

    Each master repo is optional and the cross-company check for it runs only
    when it is given — the same convention this codebase uses for ``audit_repo``.
    Every production entry point (the ``/api/v1`` surface, the extraction bridge,
    corrections and FY-close) passes all three, so the FK-bypasses-RLS gap (see
    ``CrossCompanyReference``) is closed wherever an untrusted id could enter."""
    prepared = _prepare_lines(lines)
    if (source == "extraction") != (source_item_key is not None):
        raise VoucherValidationError(
            "source_item_key is required for an extraction voucher and not "
            "allowed on any other")
    if financial_year_repo is not None:
        fy = financial_year_repo.get(fy_id)
        _require_same_company("financial year", fy_id, fy, company_id)
        _require_date_in_fy(date, fy)
    vtype = None
    if voucher_type_repo is not None:
        vtype = voucher_type_repo.get(voucher_type_id)
        _require_same_company("voucher type", voucher_type_id, vtype,
                              company_id)
    if ledger_repo is not None:
        _validate_line_ledgers(prepared, company_id, ledger_repo)
        if voucher_type_repo is not None:
            _refuse_stock_in_hand(prepared, company_id, ledger_repo, vtype)
    _validate_items(items or [], company_id, stock_repo)
    if document_repo is not None and source_document_id is not None:
        # Postgres FK checks bypass RLS, so a caller could otherwise stamp an
        # extraction draft with another company's source_document_id (see
        # CrossCompanyReference). Validate it belongs to this company too.
        _require_same_company("source document", source_document_id,
                              document_repo.get(source_document_id), company_id)
    return repo.create_draft(
        org_id=org_id, company_id=company_id, fy_id=fy_id,
        voucher_type_id=voucher_type_id, date=date, lines=prepared,
        narration=narration, source=source,
        source_document_id=source_document_id,
        source_item_key=source_item_key, created_by=created_by,
        items=list(items or []), gst=gst)


def edit_draft(repo: VoucherRepo, voucher_id: uuid.UUID, *,
               ledger_repo: Optional[LedgerRepo] = None,
               financial_year_repo: Optional[FinancialYearRepo] = None,
               date: Optional[date_t] = None, narration: Optional[str] = None,
               lines: Optional[List[DraftLineInput]] = None,
               voucher_type_repo: Optional[VoucherTypeRepo] = None
               ) -> dto.Voucher:
    """Edit a draft's header and/or replace its lines. Refuses a non-draft
    (``VoucherNotDraft``); unknown id raises ``LookupError``. When ``lines`` are
    replaced and ``ledger_repo`` is given, each new line's ledger is checked
    against the draft's own company, so an edit cannot swap in a cross-tenant
    ledger (``CrossCompanyReference``). A new ``date`` must stay within the
    draft's financial year (``DateOutsideFinancialYear``, checked when
    ``financial_year_repo`` is given)."""
    v = repo.get(voucher_id)
    if v is None:
        raise LookupError(f"voucher {voucher_id} not found")
    if v.status != "draft":
        raise VoucherNotDraft(
            f"voucher {voucher_id} is {v.status!r}, not a draft; posted vouchers "
            f"are corrected by cancel/reverse, never edited")
    if date is not None and financial_year_repo is not None:
        fy = financial_year_repo.get(v.fy_id)
        _require_same_company("financial year", v.fy_id, fy, v.company_id)
        _require_date_in_fy(date, fy)
    if date is not None or narration is not None:
        repo.update_header(voucher_id, date=date, narration=narration)
    if lines is not None:
        prepared = _prepare_lines(lines)
        if ledger_repo is not None:
            _validate_line_ledgers(prepared, v.company_id, ledger_repo)
            if voucher_type_repo is not None:
                _refuse_stock_in_hand(prepared, v.company_id, ledger_repo,
                                      voucher_type_repo.get(v.voucher_type_id))
        repo.replace_lines(voucher_id, prepared)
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
