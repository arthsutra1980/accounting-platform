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

ORM-free (P3): orchestrates the repository ports only; all money via
``app.domain.money`` / ``app.domain.bridge``.
"""
from __future__ import annotations

import uuid
from datetime import date as date_t
from typing import List, Optional

from app.domain import bridge, coa
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.party_repo import PartyRepo
from app.ports.voucher_repo import (DraftLineInput, DuplicateVoucherSource,
                                     VoucherRepo)
from app.ports.voucher_type_repo import VoucherTypeRepo
from app.services import masters_seed, vouchers

SOURCE_EXTRACTION = "extraction"

# Per-direction constants: voucher-type code, party-type label, and the generic
# system control-ledger code used when the invoice names no party.
_DIRECTION = {
    "purchase": dict(vt_code="PURCHASE", party_type="supplier",
                     control_code=coa.CODE_SUNDRY_CREDITORS,
                     default_party="Sundry Creditor"),
    "sale": dict(vt_code="SALES", party_type="customer",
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
        existing = self._ledgers.find_by_name(self._company_id, party.name)
        if existing is not None:
            if existing.party_id != party.id:
                raise bridge.UnresolvedLedgerName(
                    f"ledger {party.name!r} already exists but is not this "
                    f"party's control ledger; resolve the name clash manually")
            return existing
        # New party sub-ledger under the same group as the system control ledger
        # (Current Liabilities for AP, Current Assets for AR), carrying party_id.
        control = self._by_code(self._dir["control_code"], party.name)
        return self._ledgers.create(
            org_id=self._org_id, company_id=self._company_id,
            account_group_id=control.account_group_id, name=party.name,
            party_id=party.id, is_system=False)

    def _find_or_create_party(self) -> dto.Party:
        inv = self._inv
        existing = self._parties.find_by_name(self._company_id, inv.party_name)
        if existing is not None:
            return existing
        return self._parties.create(
            org_id=self._org_id, company_id=self._company_id,
            name=inv.party_name, party_type=self._dir["party_type"],
            gstin=inv.party_gstin or None, state_code=inv.party_state_code or "",
            address=inv.party_address or None, pincode=inv.party_pincode or None,
            registration_type=inv.party_registration_type or "Regular")


def extraction_to_draft(
        *, invoice, org_id: uuid.UUID, company_id: uuid.UUID,
        fy_id: uuid.UUID, source_document_id: uuid.UUID,
        source_item_key: int,
        voucher_repo: VoucherRepo, voucher_type_repo: VoucherTypeRepo,
        ledger_repo: LedgerRepo, account_group_repo: AccountGroupRepo,
        party_repo: PartyRepo, financial_year_repo: FinancialYearRepo,
        created_by: Optional[uuid.UUID] = None) -> dto.Voucher:
    """Bridge a classified ``invoice`` into a balanced **draft** voucher
    (``source='extraction'``) for ``company_id`` / ``fy_id``, linked to
    ``source_document_id``. ``source_item_key`` is the invoice's zero-based
    position in that document's ``extraction_json["invoices"]``. Idempotent: a
    second bridge of the same document + position + voucher type returns the
    existing draft without creating anything (C5.5).

    Raises ``BridgeError`` (bad direction / missing date / masters not seeded),
    ``UnresolvedLedgerName`` (a journal name with no ledger), or
    ``BridgeImbalance`` (a non-artifact Decimal imbalance).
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

    # Idempotency (C5.5): a draft already bridged for this invoice + type.
    existing = voucher_repo.find_by_source_document(
        company_id=company_id, source=SOURCE_EXTRACTION,
        source_document_id=source_document_id,
        source_item_key=source_item_key, voucher_type_id=vtype.id)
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

    narration = (f"Extraction draft — {direction} invoice "
                 f"{invoice.invoice_number}".rstrip())

    try:
        return vouchers.create_draft(
            voucher_repo, org_id=org_id, company_id=company_id, fy_id=fy_id,
            voucher_type_id=vtype.id, date=voucher_date, lines=lines,
            ledger_repo=ledger_repo, financial_year_repo=financial_year_repo,
            voucher_type_repo=voucher_type_repo,
            narration=narration, source=SOURCE_EXTRACTION,
            source_document_id=source_document_id,
            source_item_key=source_item_key, created_by=created_by)
    except DuplicateVoucherSource:
        # Lost a race to a concurrent bridge of the same invoice — return the
        # draft the winner created (still exactly one draft, C5.5).
        won = voucher_repo.find_by_source_document(
            company_id=company_id, source=SOURCE_EXTRACTION,
            source_document_id=source_document_id,
            source_item_key=source_item_key, voucher_type_id=vtype.id)
        assert won is not None  # the clash proves it exists
        return won
