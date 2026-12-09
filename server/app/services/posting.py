"""Posting engine (Phase C2.2–C2.4) — the sole writer of the immutable journal.

Turns a balanced ``draft`` voucher into posted ``ledger_entries`` (ADR-0020), in
**one DB transaction**, idempotently (ADR-0025 #4), with a gapless number
assigned at post (ADR-0025 #3). The transaction is the caller's (``get_db`` opens
one per request; a test shares one): this service only orchestrates the ports, so
either everything commits or — on any refusal — the whole post rolls back and
**nothing is written** (C2.4). Domain stays ORM-free (P3); money routes through
``app.domain.money``.

The post, in order:
  1. **Validate first** (C2.4): the voucher must be a ``draft`` with lines that
     balance (``SUM(debit) = SUM(credit)`` in ``Decimal``) and reference only
     valid ledgers of this company. A failure raises before any write, so the
     transaction rolls back having written nothing.
  2. **Claim** (C2.3, idempotency): the guarded ``UPDATE … WHERE status='draft'``
     (``VoucherRepo.mark_posted``). Exactly one caller claims a given voucher; a
     second/concurrent post sees 0 rows affected and returns the already-posted
     voucher unchanged — a true no-op (writes no second journal).
  3. **Number** (C2.2): allocate the next gapless series number under the
     row-locked counter and stamp it on the voucher — inside this same
     transaction, so a rollback releases the number (no gap).
  4. **Journal** (ADR-0020): append one ``ledger_entries`` row per draft line,
     mirroring its ledger + Dr/Cr + bill/cost-centre seams, with posting
     metadata and the resolved monthly ``period_id`` (C3.2, ADR-0025 #6) — a
     post into a ``locked`` period is refused before any write.

Posting is never an edit: corrections to a posted voucher go through
cancel/reverse (C3), never by mutating ``ledger_entries`` (the DB trigger from
the C2 migration forbids it structurally).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from app.domain import periods
from app.domain.money import ZERO, quantize_money
from app.domain import coa, ledger_kind
from app.domain import stock as stock_rules
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.financial_period_repo import FinancialPeriodRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_entry_repo import LedgerEntryInput, LedgerEntryRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.numbering_repo import NumberingRepo
from app.ports.stock_repo import StockEntryInput, StockRepo
from app.ports.voucher_repo import VoucherRepo
from app.ports.voucher_type_repo import VoucherTypeRepo
from app.services import audit as _audit
from app.services import cash_controls
from app.services import vouchers as vouchers_mod
from app.services import notes as notes_service
from app.services import stock_valuation
from app.services import voucher_gst


class PostingError(ValueError):
    """A voucher cannot be posted (not a draft, or a broken reference). The post
    transaction rolls back, writing nothing (C2.4)."""


class UnbalancedVoucher(PostingError):
    """Posting was refused because ``SUM(debit) != SUM(credit)`` (ADR-0020)."""


class InvalidLedgerReference(PostingError):
    """A line references a ledger that does not exist in this company."""


class CashShortfall(PostingError):
    """Posting was refused because a cash ledger the voucher credits would go
    below zero on some day to the FY end (plan 0010 K10, ADR-0028). The message
    is the K9 one. The whole post rolls back, writing nothing."""


class PeriodLocked(PostingError):
    """Posting was refused because the entry date falls in a ``locked`` monthly
    period (ADR-0025 #6). An authorised role must unlock the period first. The
    whole post rolls back, writing nothing."""


class GstDetailRefused(PostingError):
    """The GST identity blocks the post (→ 409): a purchase from a Regular
    supplier without the supplier's invoice no. / date, or a duplicate of a
    posted supplier invoice (plan 0018 A-C3)."""


class NoteRefused(PostingError):
    """A credit/debit note refused at post (→ 409): its invoice is gone, not
    live or another party's; over a per-rate / per-item limit once the notes
    posted since it was saved are counted; or a purchase return that would
    take an item below zero (plan 0018 B-C4/B-C5)."""


class StockInHandRefused(PostingError):
    """A non-opening voucher carries the STOCK_IN_HAND ledger (→ 422)."""


class ItemLinesNotAllowed(PostingError):
    """Item lines on a voucher type other than Sales / Purchase (→ 422)."""


class ItemInvariant(PostingError):
    """Σ item values exceed the sales/purchase nominal net (→ 409)."""


class OpeningStockMismatch(PostingError):
    """An opening voucher's STOCK_IN_HAND net ≠ Σ its item values (→ 409)."""


ITEMS_ONLY_SALES_PURCHASE = "Item lines are only allowed on Sales and Purchase"
OPENING_STOCK_MISMATCH = (
    "Opening stock lines don't add up to the Stock-in-Hand opening")


def _resolve_period(voucher: dto.Voucher, fy_repo: FinancialYearRepo,
                    period_repo: FinancialPeriodRepo) -> dto.FinancialPeriod:
    """Resolve the monthly period for this voucher's date and refuse a locked one
    (C3.2). Raises ``PostingError`` (unknown/out-of-range FY) or ``PeriodLocked``
    BEFORE any write, so a refusal rolls the whole post back (ADR-0025 #6)."""
    fy = fy_repo.get(voucher.fy_id)
    if fy is None:
        raise PostingError(
            f"voucher {voucher.id} references financial year {voucher.fy_id} "
            f"which does not exist in this company")
    try:
        month = periods.fy_month_index(fy.start_date, voucher.date)
    except ValueError as exc:
        raise PostingError(str(exc)) from exc
    period = period_repo.ensure(
        org_id=voucher.org_id, company_id=voucher.company_id, fy_id=fy.id,
        month=month)
    if period.status == periods.PERIOD_LOCKED:
        # Shown to the user as is (D-008): plain month name, no internal refs.
        raise PeriodLocked(
            f"{voucher.date:%B %Y} ({fy.label}) is locked. Ask an admin to "
            f"unlock it in Settings → Financial years, then post again.")
    return period


def _validate(voucher: dto.Voucher, ledgers: LedgerRepo) -> None:
    """Refuse an empty, unbalanced, or bad-reference voucher BEFORE any write.

    Raises (``UnbalancedVoucher`` / ``InvalidLedgerReference``) so the posting
    transaction rolls back having written nothing (C2.4).
    """
    if not voucher.lines:
        raise UnbalancedVoucher(
            f"voucher {voucher.id} has no lines; nothing to post")
    for ln in voucher.lines:
        led = ledgers.get(ln.ledger_id)
        if led is None or led.company_id != voucher.company_id:
            raise InvalidLedgerReference(
                f"voucher {voucher.id} line {ln.line_no} references ledger "
                f"{ln.ledger_id} which is not a valid ledger of this company")
    total_debit = sum((ln.debit for ln in voucher.lines), ZERO)
    total_credit = sum((ln.credit for ln in voucher.lines), ZERO)
    if quantize_money(total_debit) != quantize_money(total_credit):
        raise UnbalancedVoucher(
            f"voucher {voucher.id} is unbalanced: debit {total_debit} != "
            f"credit {total_credit}; posting refused (ADR-0020)")


def _enforce_cash(voucher: dto.Voucher, *, voucher_type_repo: VoucherTypeRepo,
                  financial_year_repo: FinancialYearRepo,
                  ledger_repo: LedgerRepo, entry_repo: LedgerEntryRepo,
                  account_group_repo: AccountGroupRepo) -> None:
    vtype = voucher_type_repo.get(voucher.voucher_type_id)
    if vtype is not None and vtype.nature == coa.VT_OPENING_BALANCE:
        return
    fy = financial_year_repo.get(voucher.fy_id)
    assert fy is not None                       # _resolve_period checked it
    try:
        cash_controls.enforce_no_negative_cash(
            voucher, fy=fy, ledgers=ledger_repo, groups=account_group_repo,
            entries=entry_repo)
    except cash_controls.CashShortfall as exc:
        raise CashShortfall(str(exc)) from exc


def _signed_item_total(voucher: dto.Voucher) -> Decimal:
    """Σ item values, contra lines negative (an opening contra undoes)."""
    return sum(((-x.value if x.is_contra else x.value) for x in voucher.items),
               ZERO)


def _nominal_net(voucher: dto.Voucher, kind: str, ledger_repo: LedgerRepo,
                 group_repo: AccountGroupRepo, *,
                 credit_side: Optional[bool] = None) -> Decimal:
    """|Σ Cr − Σ Dr| (sales) / |Σ Dr − Σ Cr| (purchase) over the voucher's
    ledger lines whose kind is ``sales`` / ``purchase``; ``credit_side``
    overrides the side (a credit note debits the sales nominal, a debit note
    credits the purchase one)."""
    if credit_side is None:
        credit_side = kind == "sales"
    groups: dict = {}

    def group(gid):
        if gid not in groups:
            groups[gid] = group_repo.get(gid)
        return groups[gid]
    net = ZERO
    for ln in voucher.lines:
        led = ledger_repo.get(ln.ledger_id)
        grp = group(led.account_group_id)
        lineage = ledger_kind.group_lineage(grp, group)
        if ledger_kind.ledger_kind(led, grp, None, lineage) != kind:
            continue
        net += (ln.credit - ln.debit) if credit_side else (ln.debit -
                                                           ln.credit)
    return net


def _validate_stock(voucher: dto.Voucher, vtype: dto.VoucherType,
                    ledger_repo: LedgerRepo, stock_repo: Optional[StockRepo],
                    group_repo: Optional[AccountGroupRepo],
                    fy_repo: Optional[FinancialYearRepo] = None
                    ) -> Optional[str]:
    """Plan 0012 post-time stock rules, BEFORE any write. Returns the stock row
    kind for the voucher's original (non-contra) item lines."""
    sih = ledger_repo.find_by_code(voucher.company_id, coa.CODE_STOCK_IN_HAND)
    sih_lines = [ln for ln in voucher.lines
                 if sih is not None and ln.ledger_id == sih.id]
    is_opening = vtype.nature == coa.VT_OPENING_BALANCE
    if sih_lines and not is_opening:
        raise StockInHandRefused(vouchers_mod.STOCK_IN_HAND_REFUSED)
    if is_opening:
        sih_net = sum((ln.debit - ln.credit for ln in sih_lines), ZERO)
        if quantize_money(sih_net) != quantize_money(_signed_item_total(voucher)):
            raise OpeningStockMismatch(OPENING_STOCK_MISMATCH)
    if not voucher.items:
        return None
    kind = stock_rules.kind_for_voucher_nature(vtype.nature)
    if kind is None:
        raise ItemLinesNotAllowed(ITEMS_ONLY_SALES_PURCHASE)
    if stock_repo is None:
        raise PostingError(
            f"voucher {voucher.id} has item lines but no stock repository was "
            f"given to the posting engine")
    item_ids = {x.stock_item_id for x in voucher.items}
    stock_repo.lock_items(item_ids, exclusive=(
        kind == stock_rules.KIND_PURCHASE_RETURN))
    found = stock_repo.get_items(item_ids)
    for x in voucher.items:
        it = found.get(x.stock_item_id)
        if it is None or it.company_id != voucher.company_id:
            raise PostingError(
                f"voucher {voucher.id} item line {x.line_no} references stock "
                f"item {x.stock_item_id} which is not an item of this company")
    originals = [x for x in voucher.items if not x.is_contra]
    if originals and kind in _INVOICE_STOCK_KINDS:
        if group_repo is None:
            raise PostingError(
                "posting a Sales/Purchase voucher with item lines needs the "
                "account-group repository")
        items_total = sum((x.value for x in originals), ZERO)
        side, credit_side = _INVOICE_STOCK_KINDS[kind]
        msg = stock_rules.invariant_message(
            items_total,
            _nominal_net(voucher, side, ledger_repo, group_repo,
                         credit_side=credit_side), side)
        if msg is not None:
            raise ItemInvariant(msg)
    if originals and kind == stock_rules.KIND_PURCHASE_RETURN:
        fy = fy_repo.get(voucher.fy_id) if fy_repo is not None else None
        if fy is not None:
            held = stock_valuation.return_shortfall(
                stock_repo, fy, voucher.date,
                [(found[x.stock_item_id], x.qty) for x in originals])
            if held is not None:
                raise NoteRefused(held)
    return kind


# stock kind → (ledger kind its nominal is on, whether that nominal is net
# credited): sales/purchase invoices and the notes that mirror them
_INVOICE_STOCK_KINDS = {
    stock_rules.KIND_SALES: ("sales", True),
    stock_rules.KIND_PURCHASE: ("purchase", False),
    stock_rules.KIND_SALES_RETURN: ("sales", False),
    stock_rules.KIND_PURCHASE_RETURN: ("purchase", True),
}


def _stock_rows(voucher: dto.Voucher, kind: Optional[str],
                stock_repo: StockRepo) -> List[StockEntryInput]:
    """One signed row per item line: originals by the voucher's kind; a contra
    line is the exact negation of the row it undoes, keeping that row's kind."""
    contra_src = [x.offsets_item_line_id for x in voucher.items if x.is_contra]
    undone = stock_repo.entries_for_item_lines(contra_src) if contra_src else {}
    rows: List[StockEntryInput] = []
    for x in voucher.items:
        if x.is_contra:
            orig = undone.get(x.offsets_item_line_id)
            if orig is None:
                raise PostingError(
                    f"voucher {voucher.id} item line {x.line_no} undoes a line "
                    f"that has no posted stock row")
            rows.append(StockEntryInput(
                voucher_item_line_id=x.id, stock_item_id=x.stock_item_id,
                kind=orig.kind, qty=-orig.qty, value=-orig.value,
                offsets_entry_id=orig.id))
        else:
            q, v = stock_rules.signed(kind, x.qty, x.value, False)
            rows.append(StockEntryInput(
                voucher_item_line_id=x.id, stock_item_id=x.stock_item_id,
                kind=kind, qty=q, value=v))
    return rows


def post_voucher(*, voucher_repo: VoucherRepo, numbering_repo: NumberingRepo,
                 entry_repo: LedgerEntryRepo, voucher_type_repo: VoucherTypeRepo,
                 ledger_repo: LedgerRepo,
                 financial_year_repo: FinancialYearRepo,
                 period_repo: FinancialPeriodRepo, voucher_id: uuid.UUID,
                 posted_by: Optional[uuid.UUID] = None,
                 posted_at: Optional[datetime] = None,
                 audit_repo: Optional[AuditLogRepo] = None,
                 account_group_repo: Optional[AccountGroupRepo] = None,
                 stock_repo: Optional[StockRepo] = None,
                 party_repo=None, company_repo=None
                 ) -> dto.Voucher:
    """Post a draft voucher into the immutable journal, idempotently (C2).

    Returns the posted voucher (with its gapless ``number``, ``status='posted'``
    and posting stamps). Posting an already-posted voucher is a no-op that
    returns it unchanged. Raises ``LookupError`` (unknown id), ``PostingError``
    (not a draft), ``UnbalancedVoucher`` / ``InvalidLedgerReference`` (refused —
    writes nothing). Runs inside the caller's transaction (P7).

    When ``audit_repo`` is given (the direct post path, C4.3), one
    ``voucher.post`` audit row is written on a successful fresh post — NOT on the
    idempotent no-op, and NOT for the internal contra posts of cancel/reverse/
    FY-close (those callers pass no ``audit_repo`` and record their own one row
    for the whole action, so each engine action leaves exactly one audit row).
    """
    voucher = voucher_repo.get(voucher_id)
    if voucher is None:
        raise LookupError(f"voucher {voucher_id} not found")
    if voucher.status == "posted":
        return voucher                       # idempotent: already posted
    if voucher.status != "draft":
        raise PostingError(
            f"voucher {voucher_id} is {voucher.status!r}; only a draft can be "
            f"posted (corrections go through cancel/reverse — C3)")

    # C2.4 — validate before mutating anything, so a refusal writes nothing.
    _validate(voucher, ledger_repo)
    vtype = voucher_type_repo.get(voucher.voucher_type_id)
    if vtype is None:
        raise PostingError(
            f"voucher type {voucher.voucher_type_id} not found for "
            f"voucher {voucher_id}")
    # Plan 0018 B — a note locks its invoice's row before anything else (the
    # same order as cancel/reverse of that invoice, so they cannot deadlock).
    if voucher.against_voucher_id is not None:
        voucher_repo.lock_row(voucher.against_voucher_id)
    # Plan 0012 — Stock-in-Hand guard, item type guard, opening Σ check,
    # Σitems ≤ nominal invariant; items locked FOR SHARE (still no write).
    stock_kind = _validate_stock(voucher, vtype, ledger_repo, stock_repo,
                                 account_group_repo, financial_year_repo)

    # Plan 0018 A-C3 — GST identity refusals + what to store (still no write).
    gst_plan = None
    if party_repo is not None and company_repo is not None:
        try:
            gst_plan = voucher_gst.prepare_post(voucher, voucher_gst.GstPorts(
                voucher_repo=voucher_repo, ledger_repo=ledger_repo,
                party_repo=party_repo, company_repo=company_repo,
                stock_repo=stock_repo))
        except voucher_gst.GstDetailRefused as exc:
            raise GstDetailRefused(str(exc)) from exc
        # Plan 0018 B-C4 — a note re-checked against its invoice and the notes
        # posted since it was saved (locks the invoice row; still no write).
        if voucher.against_voucher_id is not None and gst_plan is not None:
            try:
                notes_service.check_post(
                    voucher, (gst_plan.gst.lines if gst_plan.replace_lines
                              else voucher.gst_lines),
                    notes_service.NotePorts(
                        voucher_repo=voucher_repo, ledger_repo=ledger_repo,
                        company_repo=company_repo))
            except notes_service.NoteRefused as exc:
                raise NoteRefused(str(exc)) from exc

    # C3.2 — resolve the monthly period and refuse a locked one, still BEFORE
    # any write (ADR-0025 #6). The period is stamped on every journal row below.
    period = _resolve_period(voucher, financial_year_repo, period_repo)

    # Plan 0010 K10 — no negative cash (still before any write).
    if account_group_repo is not None:
        _enforce_cash(voucher, voucher_type_repo=voucher_type_repo,
                      financial_year_repo=financial_year_repo,
                      ledger_repo=ledger_repo, entry_repo=entry_repo,
                      account_group_repo=account_group_repo)

    # C2.3 — guarded, atomic claim of the voucher (idempotency + concurrency).
    posted_at = posted_at or datetime.now(timezone.utc)
    claimed = voucher_repo.mark_posted(
        voucher_id, posted_by=posted_by, posted_at=posted_at)
    if claimed == 0:
        # Lost the race (a concurrent post already claimed it) → no-op.
        already = voucher_repo.get(voucher_id)
        assert already is not None
        return already

    # Plan 0018 — store the GST snapshot (and derived lines) with the post; the
    # voucher is claimed, so only INSERTs of lines can follow.
    if gst_plan is not None:
        voucher_repo.set_gst_detail(voucher_id, gst_plan.gst,
                                    replace_lines=gst_plan.replace_lines)

    # C2.2 — assign the gapless number inside this transaction.
    number = numbering_repo.next_number(
        org_id=voucher.org_id, company_id=voucher.company_id,
        voucher_type_id=voucher.voucher_type_id, fy_id=voucher.fy_id,
        prefix=vtype.number_prefix, width=vtype.number_width)
    voucher_repo.set_number(voucher_id, number)

    # ADR-0020 — append the immutable journal mirroring the draft lines, each
    # stamped with the resolved monthly period (C3.2, ADR-0025 #6).
    entries = [
        LedgerEntryInput(
            ledger_id=ln.ledger_id, line_no=ln.line_no, entry_date=voucher.date,
            debit=ln.debit, credit=ln.credit, narration=ln.narration,
            bill_ref=ln.bill_ref, bill_type=ln.bill_type,
            cost_centre_id=ln.cost_centre_id, period_id=period.id)
        for ln in voucher.lines]
    entry_repo.add_entries(
        org_id=voucher.org_id, company_id=voucher.company_id,
        fy_id=voucher.fy_id, voucher_id=voucher_id, posted_by=posted_by,
        posted_at=posted_at, entries=entries)

    # Plan 0012 — the signed stock journal, same transaction (ADR-0030).
    if voucher.items:
        stock_repo.add_entries(
            org_id=voucher.org_id, company_id=voucher.company_id,
            fy_id=voucher.fy_id, voucher_id=voucher_id,
            entry_date=voucher.date,
            entries=_stock_rows(voucher, stock_kind, stock_repo))

    posted = voucher_repo.get(voucher_id)
    assert posted is not None

    # C4.3 — audit the post (direct path only; internal contra posts pass no
    # audit_repo so the correction/close action records the single row).
    if audit_repo is not None:
        audit_repo.record(
            org_id=posted.org_id, company_id=posted.company_id,
            actor_user_id=posted_by, entity_type=_audit.ENTITY_VOUCHER,
            entity_id=posted.id, action=_audit.ACTION_POST,
            before=_audit.voucher_snapshot(voucher),
            after=_audit.voucher_snapshot(posted))
    return posted
