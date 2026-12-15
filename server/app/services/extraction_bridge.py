"""Extraction → draft-voucher bridge (Phase C5, P4).

Maps a classified ``Invoice`` (``classify().journal[]`` — a balanced double entry
referring to ledgers by NAME, with ``float`` Dr/Cr) into a persisted **draft**
voucher + lines for one company, **without posting**. The draft goes through the
existing C1 draft service (``vouchers.create_draft``); posting stays the separate
C2 path, run later when a CA approves.

What it does (ADR-0025 #4, design.md "Extraction → draft-voucher bridge"):

  * Picks the voucher type from ``inv.direction`` (purchase → Purchase, sale →
    Sales), by stable code.
  * Resolves each ``JournalLine`` ledger NAME → a ``ledger_id`` in the company's
    CoA: the fixed tax heads + Round Off by **stable code**; the single nominal
    line (``inv.accounting_classification``) via the per-rate nominal resolver
    (C0.6, keyed on the invoice's dominant rate); the party line via the
    ``parties`` table → its AR/AP control sub-ledger (find-or-create). An
    unresolved name raises ``UnresolvedLedgerName`` — never a silent Suspense.
  * Converts the float amounts to ``Decimal`` and re-verifies ``Dr == Cr``,
    absorbing any paisa float artifact into the Round Off line ONLY
    (``bridge.rebalance_via_round_off``). Does NOT recompute GST (P4).
  * Wires ``source='extraction'`` + ``source_document_id`` + ``source_item_key``
    (the invoice's position in the document's ``extraction_json``); a re-bridge
    of the same invoice + voucher type returns the existing draft (idempotent,
    C5.5), guaranteed by
    ``UNIQUE(company, source, source_document_id, source_item_key, type)``.

``bridge_document`` (plan 0005, D1.2) runs that over every invoice of a
document's **reviewed** reading: each one is recomputed (so code decides the
journal, P4), placed in the financial year its date falls in, and bridged inside
its own savepoint, so one failure neither loses the others nor leaves a party or
ledger behind.

ORM-free (P3): orchestrates the repository ports only (the savepoint boundary is
injected); all money via ``app.domain.money`` / ``app.domain.bridge``.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date as date_t
from typing import Callable, ContextManager, List, Optional

from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from app.domain import bridge, coa, document_status, party_fields, periods
from app.domain import stock as stock_rules
from app.domain import stock_match as sm
from app.domain.validate import validate_gstin
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.document_repo import DocumentRepo
from app.ports.financial_period_repo import FinancialPeriodRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.party_repo import PartyRepo
from app.ports.retention_repo import RetentionRepo
from app.ports.stock_repo import ItemLineInput, StockRepo
from app.ports.voucher_repo import (DraftLineInput, DuplicateVoucherSource,
                                     VoucherRepo)
from app.ports.voucher_type_repo import VoucherTypeRepo
from app.services import (document_retention, fy_resolver, masters_seed,
                          posting, stock_inbox, voucher_gst, vouchers)
from app.services.extraction import recompute
from shared.models import Invoice

_log = logging.getLogger(__name__)

SOURCE_EXTRACTION = "extraction"
MAX_INVOICES_PER_DOCUMENT = 500

# Opens a nested transaction: commits on a clean exit, rolls back (and re-raises)
# on an exception.
Savepoint = Callable[[], ContextManager]

ITEM_CREATED = "created"
ITEM_EXISTING = "existing"
ITEM_ERROR = "error"

# Per-invoice error codes. A date that has no open financial year carries the
# resolver's own code (BAD_DATE, NO_FY, FY_CLOSED, FY_LOCKED, AMBIGUOUS).
NOT_BRIDGEABLE = "NOT_BRIDGEABLE"
MONTH_LOCKED = "MONTH_LOCKED"
IMBALANCE = "IMBALANCE"
UNRESOLVED_NAME = "UNRESOLVED_NAME"
INVALID_READING = "INVALID_READING"
INVALID_LINES = "INVALID_LINES"
BRIDGE_ERROR = "BRIDGE_ERROR"
INTERNAL_ERROR = "INTERNAL_ERROR"
# The invoice's voucher was cancelled; the bridge never books it again.
VOUCHER_CANCELLED = "VOUCHER_CANCELLED"
# Plan 0012b: stock lines the reviewer has not resolved / that do not add up.
STOCK_UNRESOLVED = "STOCK_UNRESOLVED"
STOCK_TOTAL_MISMATCH = "STOCK_TOTAL_MISMATCH"

_CANCELLED = "cancelled"
_CANCELLED_MESSAGE = (
    "this invoice's voucher was cancelled, so bridging will not book it again; "
    "if it should be booked, enter a manual voucher")


class SourceVoucherCancelled(bridge.BridgeError):
    """The voucher already made for this invoice + type is cancelled."""

# Per-direction constants: voucher-type code, party-type label, and the generic
# system control-ledger code used when the invoice names no party.
_DIRECTION = {
    "purchase": dict(vt_code="PURCHASE", party_type="supplier",
                     gst_kind="purchase",
                     control_code=coa.CODE_SUNDRY_CREDITORS,
                     default_party="Sundry Creditor"),
    "sale": dict(vt_code="SALES", party_type="customer", gst_kind="sales",
                 control_code=coa.CODE_SUNDRY_DEBTORS,
                 default_party="Sundry Debtor"),
}


def _parse_date(iso: str) -> date_t:
    try:
        return date_t.fromisoformat((iso or "")[:10])
    except (ValueError, TypeError):
        raise bridge.BridgeError(
            "invoice has no valid date; set the invoice date before bridging")


class _Resolver:
    """Resolves each journal-line ledger NAME → ``ledger_id`` for one invoice,
    find-or-creating per-rate nominals and the party control ledger on demand."""

    def __init__(self, *, invoice, org_id: uuid.UUID, company_id: uuid.UUID,
                 direction: str, ledger_repo: LedgerRepo,
                 account_group_repo: AccountGroupRepo, party_repo: PartyRepo):
        self._inv = invoice
        self._org_id = org_id
        self._company_id = company_id
        self._direction = direction
        self._ledgers = ledger_repo
        self._groups = account_group_repo
        self._parties = party_repo
        self._dir = _DIRECTION[direction]
        self._nominal_name = invoice.accounting_classification
        # The name classify used for the party line (its fallback when the
        # invoice named no party), so we can recognise that line.
        self._party_name = invoice.party_name or self._dir["default_party"]
        self._has_party = bool(invoice.party_name)

    def resolve(self, name: str) -> uuid.UUID:
        code = bridge.SYSTEM_LEDGER_NAME_TO_CODE.get(name)
        if code is not None:
            return self._by_code(code, name).id
        if name == self._nominal_name:
            return self._nominal().id
        if name == self._party_name:
            return self._party_control_ledger().id
        raise bridge.UnresolvedLedgerName(
            f"journal ledger name {name!r} did not resolve to a ledger in this "
            f"company's chart of accounts")

    def _by_code(self, code: str, name: str) -> dto.Ledger:
        led = self._ledgers.find_by_code(self._company_id, code)
        if led is None:
            raise bridge.UnresolvedLedgerName(
                f"system ledger {name!r} (code {code}) is not seeded for this "
                f"company; run the masters seed first")
        return led

    def _nominal(self) -> dto.Ledger:
        rate = self._inv.dominant_gst_rate or 0
        resolver = (masters_seed.resolve_purchase_nominal
                    if self._direction == "purchase"
                    else masters_seed.resolve_sales_nominal)
        return resolver(org_id=self._org_id, company_id=self._company_id,
                        rate=rate, groups=self._groups, ledgers=self._ledgers)

    def _party_control_ledger(self) -> dto.Ledger:
        # No named party → the generic system control ledger (Sundry
        # Creditors/Debtors). No dedicated party sub-ledger is created.
        if not self._has_party:
            return self._by_code(self._dir["control_code"], self._party_name)

        party = self._find_or_create_party()
        # The party's own control ledger, found by party_id (a renamed party
        # keeps its ledger; plan 0011 BE7).
        own = self._ledgers.find_by_party(party.id)
        if own is not None:
            return own
        existing = self._ledgers.find_by_name(self._company_id, party.name)
        if existing is not None:
            raise bridge.UnresolvedLedgerName(
                f"ledger {party.name!r} already exists but is not this "
                f"party's control ledger; resolve the name clash manually")
        # New party sub-ledger under the same group as the system control ledger
        # (the Sundry Creditors / Sundry Debtors sub-group, ADR-0036), carrying
        # party_id.
        control = self._by_code(self._dir["control_code"], party.name)
        return self._ledgers.create(
            org_id=self._org_id, company_id=self._company_id,
            account_group_id=control.account_group_id, name=party.name,
            party_id=party.id, is_system=False)

    def _find_or_create_party(self) -> dto.Party:
        """GSTIN first (a valid one, normalised), then the name
        (case-insensitive), else a new party (plan 0011 BE7). A match is reused
        whatever its ``party_type`` — one party may be both customer and
        supplier (Tally convention)."""
        inv = self._inv
        gstin = party_fields.normalise_gstin(inv.party_gstin)
        valid = bool(gstin) and validate_gstin(gstin)[0]
        if valid:
            existing = self._parties.find_by_gstin(self._company_id, gstin)
            if existing is not None:
                return existing
        existing = self._parties.find_by_name(self._company_id, inv.party_name)
        if existing is not None:
            return existing
        # An unvalidated GSTIN another party already holds is not stored
        # (the GSTIN is unique per company).
        if gstin and self._parties.find_by_gstin(self._company_id,
                                                 gstin) is not None:
            gstin = ""
        return self._parties.create(
            org_id=self._org_id, company_id=self._company_id,
            name=inv.party_name, party_type=self._dir["party_type"],
            gstin=gstin or None, state_code=inv.party_state_code or "",
            address=inv.party_address or None, pincode=inv.party_pincode or None,
            registration_type=inv.party_registration_type or "Regular")


def _live_draft_for(voucher_repo: VoucherRepo,
                    **key) -> Optional[dto.Voucher]:
    """The voucher already made under this idempotency key, if any. A cancelled
    one is not a booking to hand back, but it still holds the key, so a second
    can never be made: refuse."""
    found = voucher_repo.find_by_source_document(**key)
    if found is not None and found.status == _CANCELLED:
        raise SourceVoucherCancelled(_CANCELLED_MESSAGE)
    return found


def extraction_to_draft(
        *, invoice, org_id: uuid.UUID, company_id: uuid.UUID,
        fy_id: uuid.UUID, source_document_id: uuid.UUID,
        source_item_key: int,
        voucher_repo: VoucherRepo, voucher_type_repo: VoucherTypeRepo,
        ledger_repo: LedgerRepo, account_group_repo: AccountGroupRepo,
        party_repo: PartyRepo, financial_year_repo: FinancialYearRepo,
        created_by: Optional[uuid.UUID] = None,
        item_lines: Optional[List[ItemLineInput]] = None,
        stock_repo: Optional[StockRepo] = None,
        company_state_code: str = "") -> dto.Voucher:
    """Bridge a classified ``invoice`` into a balanced **draft** voucher
    (``source='extraction'``) for ``company_id`` / ``fy_id``, linked to
    ``source_document_id``. ``source_item_key`` is the invoice's zero-based
    position in that document's ``extraction_json["invoices"]``. Idempotent: a
    second bridge of the same document + position + voucher type returns the
    existing voucher, with whatever status it now has, without creating or
    changing anything (C5.5). Deleting a draft frees its key; cancelling a
    voucher does not.

    Raises ``BridgeError`` (bad direction / missing date / masters not seeded),
    ``UnresolvedLedgerName`` (a journal name with no ledger),
    ``BridgeImbalance`` (a non-artifact Decimal imbalance) or
    ``SourceVoucherCancelled``.
    """
    direction = invoice.direction
    if direction not in _DIRECTION:
        raise bridge.BridgeError(
            f"cannot bridge an invoice with direction {direction!r}; only "
            f"'purchase' and 'sale' are supported")

    vtype = voucher_type_repo.find_by_code(company_id,
                                           _DIRECTION[direction]["vt_code"])
    if vtype is None:
        raise bridge.BridgeError(
            f"voucher type {_DIRECTION[direction]['vt_code']} is not seeded for "
            f"this company; run the masters seed first")

    # Idempotency (C5.5): a voucher already made for this invoice + type.
    key = dict(company_id=company_id, source=SOURCE_EXTRACTION,
               source_document_id=source_document_id,
               source_item_key=source_item_key, voucher_type_id=vtype.id)
    existing = _live_draft_for(voucher_repo, **key)
    if existing is not None:
        return existing

    voucher_date = _parse_date(invoice.invoice_date)

    round_off = ledger_repo.find_by_code(company_id, coa.CODE_ROUND_OFF)
    if round_off is None:
        raise bridge.BridgeError(
            "Round Off ledger is not seeded for this company; run the masters "
            "seed first")

    resolver = _Resolver(
        invoice=invoice, org_id=org_id, company_id=company_id,
        direction=direction, ledger_repo=ledger_repo,
        account_group_repo=account_group_repo, party_repo=party_repo)

    raw_lines: List[DraftLineInput] = [
        DraftLineInput(
            ledger_id=resolver.resolve(jl.ledger),
            debit=bridge.journal_amount(jl.debit),
            credit=bridge.journal_amount(jl.credit))
        for jl in invoice.journal]
    if not raw_lines:
        raise bridge.BridgeError(
            "invoice has no journal lines to bridge (classify produced none)")

    lines = bridge.rebalance_via_round_off(raw_lines, round_off.id)

    if item_lines:
        _require_stock_total(item_lines, lines, direction, ledger_repo,
                             account_group_repo)

    narration = (f"Extraction draft — {direction} invoice "
                 f"{invoice.invoice_number}".rstrip())

    # Plan 0018 A4: the invoice's GST identity + per-(rate, HSN) lines.
    named = [(jl.ledger, bridge.SYSTEM_LEDGER_NAME_TO_CODE.get(jl.ledger),
              bridge.journal_amount(jl.debit), bridge.journal_amount(jl.credit))
             for jl in invoice.journal]
    gst = voucher_gst.from_extraction(
        invoice, _DIRECTION[direction]["gst_kind"], voucher_date,
        company_state_code, named)

    try:
        return vouchers.create_draft(
            voucher_repo, org_id=org_id, company_id=company_id, fy_id=fy_id,
            voucher_type_id=vtype.id, date=voucher_date, lines=lines,
            ledger_repo=ledger_repo, financial_year_repo=financial_year_repo,
            voucher_type_repo=voucher_type_repo,
            narration=narration, source=SOURCE_EXTRACTION,
            source_document_id=source_document_id,
            source_item_key=source_item_key, created_by=created_by,
            items=item_lines, stock_repo=stock_repo, gst=gst)
    except DuplicateVoucherSource:
        # Lost a race to a concurrent bridge of the same invoice — return the
        # draft the winner created (still exactly one draft, C5.5).
        won = _live_draft_for(voucher_repo, **key)
        assert won is not None  # the clash proves it exists
        return won


# --- a whole document (plan 0005, D1.2) --------------------------------------
class DocumentNotBridgeable(ValueError):
    """This kind of document is never turned into vouchers."""


class NothingToBridge(ValueError):
    """The reading holds no invoice that could become a voucher. ``items`` says
    why for each one (empty when there are no invoices at all)."""

    def __init__(self, message: str, items: Optional[List["ItemResult"]] = None):
        super().__init__(message)
        self.items = items or []


class TooManyInvoices(ValueError):
    """The reading holds more than ``MAX_INVOICES_PER_DOCUMENT`` invoices."""


@dataclass(frozen=True)
class BridgePorts:
    document_repo: DocumentRepo
    voucher_repo: VoucherRepo
    voucher_type_repo: VoucherTypeRepo
    ledger_repo: LedgerRepo
    account_group_repo: AccountGroupRepo
    party_repo: PartyRepo
    financial_year_repo: FinancialYearRepo
    period_repo: FinancialPeriodRepo
    # Plan 0012b — when all three are given, stock lines become item lines.
    stock_repo: Optional[StockRepo] = None
    mapping_repo: Optional[object] = None
    company_repo: Optional[object] = None
    # Plan 0021 — when given, the document's retention stamp is refreshed once
    # its vouchers exist.
    retention_repo: Optional[RetentionRepo] = None


@dataclass(frozen=True)
class ItemResult:
    """What happened to the invoice at ``invoice_index``."""
    invoice_index: int
    status: str                                  # created | existing | error
    voucher_id: Optional[uuid.UUID] = None
    voucher_status: Optional[str] = None
    error_code: Optional[str] = None
    message: Optional[str] = None


class _ItemError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _check_document(document: dto.Document) -> list:
    """Refuse a document that must never be booked; return its stored invoices."""
    if document.discarded_at is not None:
        raise document_status.InvalidTransition(
            "a discarded document cannot be bridged")
    if document.kind != "invoice":
        # GSTR-2A is matched against the purchase register (SOP 12), so booking
        # it would count those purchases twice.
        raise DocumentNotBridgeable(
            f"a {document.kind!r} document is never bridged into vouchers")
    if document.status == document_status.FAILED:
        raise DocumentNotBridgeable(
            "this document failed extraction; there is nothing to bridge")
    reading = document.extraction_json
    stored = reading.get("invoices") if isinstance(reading, dict) else None
    stored = stored if isinstance(stored, list) else []
    if any(isinstance(i, dict) and i.get("source") == "gstr2a" for i in stored):
        raise DocumentNotBridgeable(
            "GSTR-2A rows are reconciliation input and are never bridged")
    if document.status not in document_status.sources_of(
            document_status.BRIDGED):
        raise document_status.InvalidTransition(
            f"a {document.status!r} document cannot be bridged")
    if not stored:
        raise NothingToBridge("the document's reading holds no invoices")
    if len(stored) > MAX_INVOICES_PER_DOCUMENT:
        raise TooManyInvoices(
            f"the document holds {len(stored)} invoices; at most "
            f"{MAX_INVOICES_PER_DOCUMENT} can be bridged")
    return stored


def _require_bridgeable(invoice: Invoice) -> None:
    reasons = []
    if invoice.direction not in _DIRECTION:
        reasons.append(f"direction is {invoice.direction!r}; set it to "
                       f"'purchase' or 'sale'")
    reasons += [f"{e.code}: {e.message}" for e in invoice.exceptions
                if e.severity == "error"]
    if reasons:
        raise _ItemError(NOT_BRIDGEABLE, "; ".join(reasons))


def _require_open_month(period_repo: FinancialPeriodRepo,
                        fy: dto.FinancialYear, on: date_t) -> None:
    """Refuse at capture a draft that could not be posted (ADR-0025 #6)."""
    try:
        month = periods.fy_month_index(fy.start_date, on)
    except ValueError as exc:                    # a financial year over 12 months
        raise _ItemError(BRIDGE_ERROR, str(exc)) from exc
    period = period_repo.find(fy.id, month)
    if period is not None and period.status == periods.PERIOD_LOCKED:
        raise _ItemError(
            MONTH_LOCKED,
            f"{on.isoformat()} is in a locked month of financial year "
            f"{fy.label}; unlock the month first")


class StockTotalMismatch(bridge.BridgeError):
    """Σ item values exceed the draft's sales/purchase net (the 0012 posting
    invariant, no tolerance)."""


def _require_stock_total(item_lines: List[ItemLineInput],
                         lines: List[DraftLineInput], direction: str,
                         ledger_repo: LedgerRepo,
                         group_repo: AccountGroupRepo) -> None:
    """The exact quantity ``posting._validate_stock`` checks, so bridge and post
    never disagree (plan 0012b ADR-0031 f)."""
    kind = (stock_rules.KIND_PURCHASE if direction == "purchase"
            else stock_rules.KIND_SALES)
    total = sum((x.value for x in item_lines), Decimal("0"))
    net = posting._nominal_net(SimpleNamespace(lines=lines), kind,
                               ledger_repo, group_repo)
    if stock_rules.quantize_money(total) > stock_rules.quantize_money(net):
        kind_word = "purchase" if direction == "purchase" else "sales"
        raise StockTotalMismatch(
            f"Stock lines total ₹{stock_rules.fmt_money(total)} but the "
            f"invoice's {kind_word} lines total "
            f"₹{stock_rules.fmt_money(net)}")


def _stock_line_problem(n: int, ls: "sm.LineStock") -> str:
    if ls.status == sm.NEEDS_ITEM and ls.message == sm.MSG_NEEDS_ITEM:
        text = "needs a stock item"
    else:
        text = ls.message or "needs attention"
    return f"Line {n}: {text}"


def _stock_item_lines(raw, ports: "BridgePorts",
                      ctx) -> List[ItemLineInput]:
    """Statuses recomputed now with the party the bridge resolves; any blocking
    line → ``_ItemError(STOCK_UNRESOLVED)``; else one item line per matched line
    (plan 0012b Bridge)."""
    if ctx is None or not ctx.stock_enabled or not isinstance(raw, dict):
        return []
    _pid, statuses = stock_inbox.evaluate_invoice(raw, ctx)
    problems = [_stock_line_problem(n, ls)
                for n, ls in enumerate(statuses, start=1) if ls.blocking]
    if problems:
        raise _ItemError(STOCK_UNRESOLVED, "; ".join(problems))
    shown = stock_inbox.shown_items(raw)
    matched = [(line, ls) for line, ls in zip(shown, statuses)
               if ls.status == sm.MATCHED]
    if not matched:
        return []
    items = ports.stock_repo.get_items({ls.item.id for _l, ls in matched})
    out: List[ItemLineInput] = []
    for line, ls in matched:
        obj = stock_inbox.line_object(line)
        item = items[ls.item.id]
        qty = sm.line_qty(obj)
        value = sm.line_value(obj)
        rate = (value / qty).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        gst = sm._dec(obj.gst_rate)
        if gst is None or gst not in stock_rules.GST_RATES:
            gst = item.gst_rate
        out.append(ItemLineInput(
            stock_item_id=item.id, qty=qty, unit=item.unit, rate=rate,
            value=value, gst_rate=gst))
    return out


def _journal_breakdown(invoice: Invoice) -> str:
    return "; ".join(
        f"{ln.ledger} Dr {bridge.journal_amount(ln.debit)} "
        f"Cr {bridge.journal_amount(ln.credit)}" for ln in invoice.journal)


def _company_state(ports: "BridgePorts", company_id: uuid.UUID) -> str:
    if ports.company_repo is None:
        return ""
    company = ports.company_repo.get(company_id)
    return (company.state_code or "") if company is not None else ""


def _bridge_invoice(raw, index: int, document: dto.Document, ports: BridgePorts,
                    created_by: Optional[uuid.UUID],
                    stock_ctx=None) -> dto.Voucher:
    try:
        invoice = recompute(Invoice.model_validate(raw))
    except ValueError as exc:
        _log.warning("document %s invoice %s: unreadable stored reading",
                     document.id, index, exc_info=True)
        raise _ItemError(
            INVALID_READING,
            "the stored reading of this invoice is invalid; review and save "
            "it again") from exc
    _require_bridgeable(invoice)
    item_lines = _stock_item_lines(raw, ports, stock_ctx)
    fy = fy_resolver.resolve_fy_for_date(
        ports.financial_year_repo, document.company_id, invoice.invoice_date)
    _require_open_month(ports.period_repo, fy,
                        fy_resolver.parse_entry_date(invoice.invoice_date))
    try:
        return extraction_to_draft(
            invoice=invoice, org_id=document.org_id,
            company_id=document.company_id, fy_id=fy.id,
            source_document_id=document.id, source_item_key=index,
            voucher_repo=ports.voucher_repo,
            voucher_type_repo=ports.voucher_type_repo,
            ledger_repo=ports.ledger_repo,
            account_group_repo=ports.account_group_repo,
            party_repo=ports.party_repo,
            financial_year_repo=ports.financial_year_repo,
            created_by=created_by, item_lines=item_lines,
            stock_repo=ports.stock_repo,
            company_state_code=_company_state(ports, document.company_id))
    except StockTotalMismatch as exc:
        raise _ItemError(STOCK_TOTAL_MISMATCH, str(exc)) from exc
    except bridge.BridgeImbalance as exc:
        raise _ItemError(
            IMBALANCE, f"{exc}. Lines: {_journal_breakdown(invoice)}") from exc


def bridge_document(document: dto.Document, ports: BridgePorts, *,
                    savepoint: Savepoint,
                    created_by: Optional[uuid.UUID] = None
                    ) -> List[ItemResult]:
    """Turn every invoice of ``document``'s stored reading into a draft voucher
    and set the document's status. One result per invoice, in stored order.

    Must run under ``use_company`` for the document's company, inside the
    caller's tenant-scoped transaction. The caller has already established that
    the document belongs to that company. The document row is locked until the
    transaction ends and re-read under the lock.

    Re-bridging never overwrites or regenerates a voucher (D1.3.2). An invoice
    with a live (not cancelled) voucher, of any type, is reported ``existing``
    with that voucher's current status and left untouched — an edited draft keeps
    its edits, a posted voucher is not resynced, and flipping the direction
    cannot book it a second time. A deleted draft is gone, so its invoice is
    bridged afresh from the current reading. An invoice whose only voucher is
    cancelled gets a ``VOUCHER_CANCELLED`` error naming it, and nothing is made,
    whatever its direction now is. The status becomes ``bridged`` when every invoice in the reading
    has a voucher that is not cancelled, else ``partially_bridged`` (an
    unbridgeable invoice counts as not booked); it never moves backwards.

    Raises ``LookupError`` (gone), ``DocumentNotBridgeable``,
    ``document_status.InvalidTransition``, ``TooManyInvoices`` or
    ``NothingToBridge``; in every case nothing is written.
    """
    locked = ports.document_repo.get_for_update(document.id)
    if locked is None:
        raise LookupError(f"document {document.id} not found")
    stored = _check_document(locked)

    live: dict = {}                       # position → its voucher
    cancelled: dict = {}                  # position → a cancelled voucher
    for v in ports.voucher_repo.list_for_source_document(
            company_id=locked.company_id, source_document_id=locked.id):
        if v.source != SOURCE_EXTRACTION:
            continue
        held = cancelled if v.status == _CANCELLED else live
        held.setdefault(v.source_item_key, v)

    stock_ctx = None
    if (ports.stock_repo is not None and ports.mapping_repo is not None
            and ports.company_repo is not None):
        stock_ctx = stock_inbox.load_context(
            company_repo=ports.company_repo, stock_repo=ports.stock_repo,
            mapping_repo=ports.mapping_repo, party_repo=ports.party_repo,
            company_id=locked.company_id)

    results: List[ItemResult] = []
    for index, raw in enumerate(stored):
        existing = live.get(index)
        if existing is not None:
            results.append(ItemResult(index, ITEM_EXISTING, existing.id,
                                      existing.status))
            continue
        void = cancelled.get(index)
        if void is not None:
            results.append(ItemResult(
                index, ITEM_ERROR, void.id, void.status,
                error_code=VOUCHER_CANCELLED, message=_CANCELLED_MESSAGE))
            continue
        try:
            with savepoint():
                voucher = _bridge_invoice(raw, index, locked, ports,
                                          created_by, stock_ctx)
        except _ItemError as exc:
            error = (exc.code, str(exc))
        except fy_resolver.FYResolutionError as exc:
            error = (exc.code, str(exc))
        except bridge.UnresolvedLedgerName as exc:
            error = (UNRESOLVED_NAME, str(exc))
        except bridge.BridgeError as exc:
            error = (BRIDGE_ERROR, str(exc))
        except vouchers.VoucherValidationError as exc:
            error = (INVALID_LINES, str(exc))
        except Exception:  # noqa: BLE001 - isolate the invoice, never echo SQL
            _log.error("document %s invoice %s: bridge failed", locked.id,
                       index, exc_info=True)
            error = (INTERNAL_ERROR,
                     "this invoice could not be saved; check its field values "
                     "and bridge again")
        else:
            results.append(ItemResult(index, ITEM_CREATED, voucher.id,
                                      voucher.status))
            continue
        results.append(ItemResult(index, ITEM_ERROR, error_code=error[0],
                                  message=error[1]))

    if all(r.error_code == NOT_BRIDGEABLE for r in results):
        raise NothingToBridge("no invoice in this document can be bridged",
                              results)

    complete = all(r.status != ITEM_ERROR for r in results)
    target = (document_status.BRIDGED if complete
              else document_status.PARTIALLY_BRIDGED)
    # Conditional on the current status, so a bridged document stays bridged.
    ports.document_repo.transition_status(
        locked.id, status=target,
        allowed_from=document_status.sources_of(target))
    if ports.retention_repo is not None:
        document_retention.restamp(ports.retention_repo, locked.company_id,
                                   locked.id)
    return results
