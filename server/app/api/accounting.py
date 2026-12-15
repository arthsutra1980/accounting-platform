"""Accounting-engine API surface (Module 6, Phase C4.4, ADR-0019).

Exposes the engine (lifecycle stages 6–10) over ``/api/v1``, tenant-scoped: every
route runs under the active company's RLS context (``tenant_context``) and behind
a per-company permission check (``require_permission``) — maker-checker (SRS §6):
makers create/edit **drafts** (``vouchers:write``), checkers **post / cancel /
reverse** (``vouchers:post``) and control periods / FY close / opening
regeneration (``periods:manage``); the irreversible final FY lock needs
``fy:finalize``; reports (trial balance, ledger view) follow ``reports:read``. A cross-company or
unauthorised call is 403; a row in another tenant reads as 404 (RLS hides it).

The handlers orchestrate the engine services (``vouchers`` / ``posting`` /
``corrections`` / ``periods`` / ``fy_close`` / ``trial_balance`` / the
``masters_seed`` seed) with the repository ports from ``deps`` — all inside the
request's one RLS-scoped transaction (``get_db``), so a post either commits whole
or rolls back writing nothing. Money crosses as decimal strings → ``Decimal`` via
``app.domain.money`` (ADR-0021), never float. Every state-changing action writes
exactly one ``audit_logs`` row (C4.3).
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from app.deps import (get_account_group_repo, get_audit_log_repo,
                      get_company_repo, get_document_repo, get_party_repo,
                      get_financial_period_repo, get_financial_year_repo,
                      get_ledger_entry_repo, get_ledger_repo,
                      get_numbering_repo, get_retention_repo, get_stock_repo,
                      get_voucher_repo, get_voucher_type_repo)
from app.domain import coa, ledger_kind
from app.domain import periods as domain_periods
from app.domain.money import to_decimal
from app.ports.session_store import SessionData
from app.ports.voucher_repo import (DraftLineInput, DuplicateVoucherSource,
                                    GstDetailInput)
from app.services import document_retention
from app.services import (account_groups, authz, company_setup, corrections,
                          fy_close)
from app.services import ledgers as ledger_service
from app.services import (masters_seed, opening_balances, periods, posting,
                          trial_balance, voucher_gst, vouchers)
from app.services import notes as notes_service

from .schemas import (CancelVoucherIn, FinancialYearIn, FYCloseIn, FYLockIn,
                      LedgerCreateIn,
                      PeriodActionIn, RegenerateOpeningIn, ReverseVoucherIn,
                      VoucherDraftEditIn, VoucherDraftIn, VoucherLineIn)
from .security import require_permission, tenant_context
from .serializers import (financial_period_dict, financial_year_dict,
                          ledger_dict, ledger_view_dict, trial_balance_dict,
                          voucher_dict, voucher_type_dict)

router = APIRouter(prefix="/api/v1", tags=["accounting"])

WriteCtx = Annotated[SessionData, Depends(tenant_context)]


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"{field} must be an ISO date (YYYY-MM-DD)") from exc


def _lines(lines: List[VoucherLineIn]) -> List[DraftLineInput]:
    """Map inbound JSON lines to the port's DraftLineInput, amounts → Decimal
    (ADR-0021). The service quantizes + enforces the Dr-XOR-Cr rule."""
    return [
        DraftLineInput(
            ledger_id=ln.ledger_id, debit=to_decimal(ln.debit or "0"),
            credit=to_decimal(ln.credit or "0"), narration=ln.narration,
            bill_ref=ln.bill_ref, bill_type=ln.bill_type,
            cost_centre_id=ln.cost_centre_id)
        for ln in lines]


@contextmanager
def _fy_close_errors():
    """Map the FY close / lock / regenerate service errors to HTTP: a year that
    is not in this company → 404; a refused state or posting → 409."""
    try:
        yield
    except fy_close.FinancialYearNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (fy_close.CloseError, corrections.CorrectionError,
            posting.PostingError) as exc:     # PostingError covers PeriodLocked
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


def _posting_ports(voucher_repo, numbering_repo, entry_repo, voucher_type_repo,
                   ledger_repo, fy_repo, period_repo,
                   stock_repo) -> corrections.PostingPorts:
    return corrections.PostingPorts(
        voucher_repo=voucher_repo, numbering_repo=numbering_repo,
        entry_repo=entry_repo, voucher_type_repo=voucher_type_repo,
        ledger_repo=ledger_repo, financial_year_repo=fy_repo,
        period_repo=period_repo, stock_repo=stock_repo)


# ---------------------------------------------------------------------------
# Masters-lite reads (vouchers:read) — the ledgers + voucher types a client
# needs to reference when capturing a draft, and the ledger-view drill-down.
# ---------------------------------------------------------------------------
@router.get("/ledgers")
def list_ledgers(session: WriteCtx,
                 _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                 ledger_repo=Depends(get_ledger_repo),
                 group_repo=Depends(get_account_group_repo),
                 party_repo=Depends(get_party_repo)):
    """Ledgers for the active company (RLS-scoped), each with its group name,
    nature and ``kind`` (plan 0009 contract C1). One list query per table."""
    company_id = session.active_company_id
    rows = ledger_repo.list_for_company(company_id)
    groups = ledger_kind.by_id(group_repo.list_for_company(company_id))
    parties = ledger_kind.by_id(party_repo.list_for_company(company_id))
    return {"ledgers": [
        ledger_dict(x, ledger_kind.ledger_facts(x, groups, parties))
        for x in rows]}


@router.post("/ledgers", status_code=201)
def create_ledger(body: LedgerCreateIn, session: WriteCtx,
                  _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                  ledger_repo=Depends(get_ledger_repo),
                  group_repo=Depends(get_account_group_repo),
                  party_repo=Depends(get_party_repo),
                  audit_repo=Depends(get_audit_log_repo)):
    """Create a bank / expense / customer / supplier ledger (contract C3).
    Audited as ``ledger.create``; the response is the C1 ledger object."""
    company_id = session.active_company_id
    try:
        led = ledger_service.create_ledger(
            ledger_service.NewLedger(
                kind=body.kind, name=body.name,
                account_group_id=body.account_group_id, gstin=body.gstin,
                state_code=body.state_code,
                reverse_charge_default=body.reverse_charge_default),
            org_id=session.active_org_id, company_id=company_id,
            actor_user_id=session.user_id, groups=group_repo,
            ledgers=ledger_repo, parties=party_repo, audit_repo=audit_repo)
    except ledger_service.LedgerInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ledger_service.LedgerNameTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ledger_service.GroupNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    groups = ledger_kind.by_id(group_repo.list_for_company(company_id))
    party = party_repo.get(led.party_id) if led.party_id else None
    facts = ledger_kind.ledger_facts(
        led, groups, {party.id: party} if party else {})
    return {"ledger": ledger_dict(led, facts)}


@router.get("/account-groups")
def list_account_groups(session: WriteCtx,
                        _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                        group_repo=Depends(get_account_group_repo),
                        ledger_repo=Depends(get_ledger_repo)):
    """Account groups for the active company (RLS-scoped) — contract C2, plus
    the G1 counts and flags (plan 0015)."""
    return {"account_groups": account_groups.group_rows(
        session.active_company_id, groups=group_repo, ledgers=ledger_repo)}


@router.get("/voucher-types")
def list_voucher_types(session: WriteCtx,
                       _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                       voucher_type_repo=Depends(get_voucher_type_repo)):
    """Voucher types for the active company (RLS-scoped)."""
    rows = voucher_type_repo.list_for_company(session.active_company_id)
    return {"voucher_types": [voucher_type_dict(v) for v in rows]}


@router.get("/financial-years")
def list_financial_years(session: WriteCtx,
                         _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                         fy_repo=Depends(get_financial_year_repo),
                         voucher_repo=Depends(get_voucher_repo),
                         voucher_type_repo=Depends(get_voucher_type_repo)):
    """Financial years for the active company (RLS-scoped). Clients use this to
    pick the FY for the trial balance / vouchers views. Each carries
    ``is_earliest`` and its live ``opening`` voucher (plan 0010 K4)."""
    company_id = session.active_company_id
    rows = fy_repo.list_for_company(company_id)
    earliest = min(rows, key=lambda f: f.start_date).id if rows else None
    vtype = voucher_type_repo.find_by_code(company_id, coa.CODE_OPENING_BALANCE)
    openings = (fy_close.live_openings(
        voucher_repo.list_for_company(company_id), vtype.id)
        if vtype is not None and rows else {})

    def _row(f):
        live = openings.get(f.id)
        return {**financial_year_dict(f), "is_earliest": f.id == earliest,
                "opening": {"status": "posted" if live else "none",
                            "voucher_id": str(live.id) if live else None}}
    return {"financial_years": [_row(f) for f in rows]}


@router.get("/financial-years/{fy_id}/periods")
def list_periods(fy_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                 fy_repo=Depends(get_financial_year_repo),
                 period_repo=Depends(get_financial_period_repo)):
    """The FY's 12 monthly periods, month 1..12, with dates + labels (K6)."""
    fy = fy_repo.get(fy_id)
    if fy is None or fy.company_id != session.active_company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Financial year not found")
    rows = sorted(period_repo.list_for_fy(fy.id), key=lambda p: p.month)
    out = []
    for p in rows:
        start, end, label = domain_periods.period_bounds(
            fy.start_date, fy.end_date, p.month)
        out.append({**financial_period_dict(p),
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(), "label": label})
    return {"periods": out}


# ---------------------------------------------------------------------------
# Draft voucher CRUD (maker — vouchers:write; reads — vouchers:read)
# ---------------------------------------------------------------------------
@router.post("/vouchers", status_code=201)
def create_voucher(body: VoucherDraftIn, session: WriteCtx,
                   _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                   voucher_repo=Depends(get_voucher_repo),
                   ledger_repo=Depends(get_ledger_repo),
                   financial_year_repo=Depends(get_financial_year_repo),
                   voucher_type_repo=Depends(get_voucher_type_repo),
                   document_repo=Depends(get_document_repo),
                   retention=Depends(get_retention_repo)):
    """Create a draft voucher (no ledger impact until POST). A Sales/Purchase
    draft starts ``gst_detail_status='incomplete'`` — its GST lines are derived
    when it is posted (plan 0018 A-C3)."""
    vtype = voucher_type_repo.get(body.voucher_type_id)
    if vtype is not None and vtype.nature in ("credit_note", "debit_note"):
        # a raw-line draft would carry no original, reason or limits
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Credit and debit notes are created from New entry "
            "(POST /entries), not as raw-line vouchers")
    gst = (GstDetailInput(gst_detail_status="incomplete")
           if vtype is not None and voucher_gst.is_gst_nature(vtype.nature)
           and body.source == "manual" else None)
    try:
        v = vouchers.create_draft(
            voucher_repo, org_id=session.active_org_id,
            company_id=session.active_company_id, fy_id=body.fy_id,
            voucher_type_id=body.voucher_type_id,
            date=_parse_date(body.date, "date"), lines=_lines(body.lines),
            ledger_repo=ledger_repo, financial_year_repo=financial_year_repo,
            voucher_type_repo=voucher_type_repo, document_repo=document_repo,
            narration=body.narration, source=body.source,
            source_document_id=body.source_document_id,
            source_item_key=body.source_item_key,
            created_by=session.user_id, gst=gst)
    except vouchers.CrossCompanyReference as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except vouchers.VoucherValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except DuplicateVoucherSource as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    document_retention.restamp_for_voucher(retention, v)
    return {"voucher": voucher_dict(v)}


@router.get("/vouchers")
def list_vouchers(session: WriteCtx,
                  _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                  voucher_repo=Depends(get_voucher_repo),
                  status_: Optional[str] = Query(None, alias="status"),
                  invoice_no: Optional[str] = Query(None, max_length=64)):
    """Vouchers for the active company (RLS-scoped), optionally by status and
    by invoice no. (normalised contains-match, plan 0018 A-C5)."""
    rows = voucher_repo.list_for_company(session.active_company_id,
                                         status=status_, invoice_no=invoice_no)
    return {"vouchers": [voucher_dict(v) for v in rows]}


@router.get("/vouchers/{voucher_id}")
def get_voucher(voucher_id: uuid.UUID, session: WriteCtx,
                _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                voucher_repo=Depends(get_voucher_repo),
                ledger_repo=Depends(get_ledger_repo),
                company_repo=Depends(get_company_repo)):
    """One voucher. A Sales / Purchase voucher also carries its credit/debit
    ``notes`` and, while it is posted and live, ``note_balance`` — what is still
    creditable / debitable (plan 0018 B-C6)."""
    v = voucher_repo.get(voucher_id)
    if v is None:                      # RLS hides other tenants → 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    out = voucher_dict(v)
    try:
        extras = notes_service.detail_extras(v, notes_service.NotePorts(
            voucher_repo=voucher_repo, ledger_repo=ledger_repo,
            company_repo=company_repo))
    except notes_service.NoteRefused:
        extras = None
    if extras is not None:
        out.update(extras)
    return {"voucher": out}


@router.put("/vouchers/{voucher_id}")
def edit_voucher(voucher_id: uuid.UUID, body: VoucherDraftEditIn,
                 session: WriteCtx,
                 _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                 voucher_repo=Depends(get_voucher_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 financial_year_repo=Depends(get_financial_year_repo),
                 voucher_type_repo=Depends(get_voucher_type_repo),
                 party_repo=Depends(get_party_repo),
                 company_repo=Depends(get_company_repo),
                 stock_repo=Depends(get_stock_repo),
                 retention=Depends(get_retention_repo)):
    """Edit a draft's header, invoice fields and/or replace its lines (drafts
    only)."""
    if voucher_repo.get(voucher_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    try:
        v = vouchers.edit_draft(
            voucher_repo, voucher_id, ledger_repo=ledger_repo,
            financial_year_repo=financial_year_repo,
            date=_parse_date(body.date, "date") if body.date else None,
            narration=body.narration,
            lines=_lines(body.lines) if body.lines is not None else None,
            voucher_type_repo=voucher_type_repo)
        gst_ports = voucher_gst.GstPorts(
            voucher_repo=voucher_repo, ledger_repo=ledger_repo,
            party_repo=party_repo, company_repo=company_repo,
            stock_repo=stock_repo)
        if body.lines is not None:
            v = voucher_gst.clear_stale_lines(v, gst_ports)
        provided = {k: getattr(body, k) for k in (
            "party_invoice_no", "party_invoice_date", "external_invoice_no")
            if k in body.model_fields_set}
        if provided:
            v = voucher_gst.edit_identity(v, provided, effective_date=v.date,
                                          ports=gst_ports)
    except vouchers.CrossCompanyReference as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (vouchers.VoucherValidationError,
            voucher_gst.GstIdentityError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except vouchers.VoucherNotDraft as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    document_retention.restamp_for_voucher(retention, v)   # a re-dated draft
    return {"voucher": voucher_dict(v)}


@router.delete("/vouchers/{voucher_id}")
def delete_voucher(voucher_id: uuid.UUID, session: WriteCtx,
                   _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                   voucher_repo=Depends(get_voucher_repo),
                   retention=Depends(get_retention_repo)):
    """Delete a draft (its lines cascade). A posted voucher cannot be deleted."""
    existing = voucher_repo.get(voucher_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    try:
        vouchers.delete_draft(voucher_repo, voucher_id)
    except vouchers.VoucherNotDraft as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    document_retention.restamp_for_voucher(retention, existing)
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Post / cancel / reverse (checker — vouchers:post)
# ---------------------------------------------------------------------------
@router.post("/vouchers/{voucher_id}/post")
def post_voucher(voucher_id: uuid.UUID, session: WriteCtx,
                 _perm=Depends(require_permission(authz.VOUCHERS_POST)),
                 voucher_repo=Depends(get_voucher_repo),
                 numbering_repo=Depends(get_numbering_repo),
                 entry_repo=Depends(get_ledger_entry_repo),
                 voucher_type_repo=Depends(get_voucher_type_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 fy_repo=Depends(get_financial_year_repo),
                 period_repo=Depends(get_financial_period_repo),
                 stock_repo=Depends(get_stock_repo),
                 group_repo=Depends(get_account_group_repo),
                 audit_repo=Depends(get_audit_log_repo),
                 party_repo=Depends(get_party_repo),
                 company_repo=Depends(get_company_repo),
                 retention=Depends(get_retention_repo)):
    """Post a draft into the immutable journal (idempotent, balanced, numbered,
    period-checked, no negative cash — plan 0010 K10). Audited as
    ``voucher.post``."""
    if voucher_repo.get(voucher_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    try:
        v = posting.post_voucher(
            voucher_repo=voucher_repo, numbering_repo=numbering_repo,
            entry_repo=entry_repo, voucher_type_repo=voucher_type_repo,
            ledger_repo=ledger_repo, financial_year_repo=fy_repo,
            period_repo=period_repo, voucher_id=voucher_id,
            posted_by=session.user_id, audit_repo=audit_repo,
            account_group_repo=group_repo, stock_repo=stock_repo,
            party_repo=party_repo, company_repo=company_repo)
    except (posting.PeriodLocked, posting.CashShortfall, posting.ItemInvariant,
            posting.OpeningStockMismatch, posting.GstDetailRefused,
            posting.NoteRefused) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except posting.PostingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    document_retention.restamp_for_voucher(retention, v)
    return {"voucher": voucher_dict(v)}


@router.post("/vouchers/{voucher_id}/cancel")
def cancel_voucher(voucher_id: uuid.UUID, body: CancelVoucherIn,
                   session: WriteCtx,
                   _perm=Depends(require_permission(authz.VOUCHERS_POST)),
                   voucher_repo=Depends(get_voucher_repo),
                   numbering_repo=Depends(get_numbering_repo),
                   entry_repo=Depends(get_ledger_entry_repo),
                   voucher_type_repo=Depends(get_voucher_type_repo),
                   ledger_repo=Depends(get_ledger_repo),
                   fy_repo=Depends(get_financial_year_repo),
                   period_repo=Depends(get_financial_period_repo),
                   stock_repo=Depends(get_stock_repo),
                   audit_repo=Depends(get_audit_log_repo)):
    """Cancel a posted voucher via a same-dated contra (reason required).
    Audited as ``voucher.cancel``."""
    if voucher_repo.get(voucher_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    ports = _posting_ports(voucher_repo, numbering_repo, entry_repo,
                           voucher_type_repo, ledger_repo, fy_repo, period_repo,
                           stock_repo)
    try:
        v = corrections.cancel_voucher(
            ports=ports, voucher_id=voucher_id, reason=body.reason,
            narration=body.narration, posted_by=session.user_id,
            audit_repo=audit_repo)
    except posting.PeriodLocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except corrections.CorrectionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except vouchers.VoucherValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"voucher": voucher_dict(v)}


@router.post("/vouchers/{voucher_id}/reverse")
def reverse_voucher(voucher_id: uuid.UUID, body: ReverseVoucherIn,
                    session: WriteCtx,
                    _perm=Depends(require_permission(authz.VOUCHERS_POST)),
                    voucher_repo=Depends(get_voucher_repo),
                    numbering_repo=Depends(get_numbering_repo),
                    entry_repo=Depends(get_ledger_entry_repo),
                    voucher_type_repo=Depends(get_voucher_type_repo),
                    ledger_repo=Depends(get_ledger_repo),
                    fy_repo=Depends(get_financial_year_repo),
                    period_repo=Depends(get_financial_period_repo),
                    stock_repo=Depends(get_stock_repo),
                    audit_repo=Depends(get_audit_log_repo)):
    """Reverse a posted voucher with a new dated reversal voucher (reason
    required). The original stays posted. Audited as ``voucher.reverse``."""
    if voucher_repo.get(voucher_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voucher not found")
    ports = _posting_ports(voucher_repo, numbering_repo, entry_repo,
                           voucher_type_repo, ledger_repo, fy_repo, period_repo,
                           stock_repo)
    try:
        v = corrections.reverse_voucher(
            ports=ports, voucher_id=voucher_id,
            reversal_date=_parse_date(body.reversal_date, "reversal_date"),
            reason=body.reason, narration=body.narration,
            posted_by=session.user_id, audit_repo=audit_repo)
    except posting.PeriodLocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except corrections.CorrectionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except vouchers.VoucherValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"voucher": voucher_dict(v)}


# ---------------------------------------------------------------------------
# Financial years + period control (periods:manage)
# ---------------------------------------------------------------------------
@router.post("/financial-years", status_code=201)
def create_financial_year(body: FinancialYearIn, session: WriteCtx,
                          _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                          fy_repo=Depends(get_financial_year_repo),
                          period_repo=Depends(get_financial_period_repo),
                          stock_repo=Depends(get_stock_repo),
                          group_repo=Depends(get_account_group_repo),
                          ledger_repo=Depends(get_ledger_repo),
                          voucher_type_repo=Depends(get_voucher_type_repo)):
    """Create a financial year (with its 12 open monthly periods) and ensure the
    company's masters-lite chart of accounts is seeded (idempotent). This is the
    FY-create path (C3.1) the engine needs before any voucher can be captured."""
    if fy_repo.find_by_label(session.active_company_id, body.label) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Financial year {body.label!r} already exists")
    start_date = _parse_date(body.start_date, "start_date")
    end_date = _parse_date(body.end_date, "end_date")
    # K5 (plan 0010): years are contiguous — no gap, no overlap.
    try:
        company_setup.check_contiguous(
            fy_repo.list_for_company(session.active_company_id), start_date)
    except company_setup.FYInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    # Masters-lite seed (idempotent) so ledgers + voucher types exist (C0.4).
    masters_seed.seed_company_masters(
        org_id=session.active_org_id, company_id=session.active_company_id,
        groups=group_repo, ledgers=ledger_repo, voucher_types=voucher_type_repo)
    fy = periods.create_financial_year(
        fy_repo=fy_repo, period_repo=period_repo,
        org_id=session.active_org_id, company_id=session.active_company_id,
        start_date=start_date, end_date=end_date, label=body.label)
    return {"financial_year": financial_year_dict(fy)}


@router.post("/financial-years/{fy_id}/periods/{month}/lock")
def lock_period(fy_id: uuid.UUID, month: int, body: PeriodActionIn,
                session: WriteCtx,
                _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                fy_repo=Depends(get_financial_year_repo),
                period_repo=Depends(get_financial_period_repo),
                stock_repo=Depends(get_stock_repo),
                audit_repo=Depends(get_audit_log_repo)):
    """Lock a monthly period (posting into it is then refused). Audited."""
    try:
        p = periods.lock_period(
            fy_repo=fy_repo, period_repo=period_repo, fy_id=fy_id, month=month,
            actor_user_id=session.user_id, reason=body.reason,
            audit_repo=audit_repo)
    except periods.PeriodError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return {"period": financial_period_dict(p)}


@router.post("/financial-years/{fy_id}/periods/{month}/unlock")
def unlock_period(fy_id: uuid.UUID, month: int, body: PeriodActionIn,
                  session: WriteCtx,
                  _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                  fy_repo=Depends(get_financial_year_repo),
                  period_repo=Depends(get_financial_period_repo),
                  stock_repo=Depends(get_stock_repo),
                  audit_repo=Depends(get_audit_log_repo)):
    """Unlock a monthly period (refused once the FY is finally locked). Audited."""
    try:
        p = periods.unlock_period(
            fy_repo=fy_repo, period_repo=period_repo, fy_id=fy_id, month=month,
            actor_user_id=session.user_id, reason=body.reason,
            audit_repo=audit_repo)
    except periods.PeriodError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"period": financial_period_dict(p)}


@router.post("/financial-years/{fy_id}/close")
def close_financial_year(fy_id: uuid.UUID, body: FYCloseIn, session: WriteCtx,
                         _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                         voucher_repo=Depends(get_voucher_repo),
                         numbering_repo=Depends(get_numbering_repo),
                         entry_repo=Depends(get_ledger_entry_repo),
                         voucher_type_repo=Depends(get_voucher_type_repo),
                         ledger_repo=Depends(get_ledger_repo),
                         fy_repo=Depends(get_financial_year_repo),
                         period_repo=Depends(get_financial_period_repo),
                         stock_repo=Depends(get_stock_repo),
                         group_repo=Depends(get_account_group_repo),
                         audit_repo=Depends(get_audit_log_repo)):
    """Close ``fy_id`` and carry balance-sheet opening balances into ``new_fy_id``
    (P&L → Retained Earnings); locks the prior FY's 12 periods. Audited as
    ``fy.close``. Returns the generated opening voucher (or null)."""
    ports = _posting_ports(voucher_repo, numbering_repo, entry_repo,
                           voucher_type_repo, ledger_repo, fy_repo, period_repo,
                           stock_repo)
    with _fy_close_errors():
        opening = fy_close.close_financial_year(
            ports=ports, group_repo=group_repo, prior_fy_id=fy_id,
            new_fy_id=body.new_fy_id, actor_user_id=session.user_id,
            audit_repo=audit_repo)
        stock = fy_close.stock_summary(fy_id, ports)
    return {"opening_voucher": voucher_dict(opening) if opening else None,
            "stock": stock}


@router.post("/financial-years/{fy_id}/regenerate-opening")
def regenerate_opening(fy_id: uuid.UUID, body: RegenerateOpeningIn,
                       session: WriteCtx,
                       _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                       voucher_repo=Depends(get_voucher_repo),
                       numbering_repo=Depends(get_numbering_repo),
                       entry_repo=Depends(get_ledger_entry_repo),
                       voucher_type_repo=Depends(get_voucher_type_repo),
                       ledger_repo=Depends(get_ledger_repo),
                       fy_repo=Depends(get_financial_year_repo),
                       period_repo=Depends(get_financial_period_repo),
                       stock_repo=Depends(get_stock_repo),
                       group_repo=Depends(get_account_group_repo),
                       audit_repo=Depends(get_audit_log_repo)):
    """Re-derive the opening balances closed FY ``fy_id`` carried into
    ``new_fy_id`` after a prior-year adjustment (reason required). A no-op when
    nothing changed; otherwise the stale opening is cancelled and a new one
    posted, audited as ``fy.opening.regenerate``. Returns the live opening
    voucher (or null)."""
    ports = _posting_ports(voucher_repo, numbering_repo, entry_repo,
                           voucher_type_repo, ledger_repo, fy_repo, period_repo,
                           stock_repo)
    with _fy_close_errors():
        opening = fy_close.regenerate_opening_balance(
            ports=ports, group_repo=group_repo, prior_fy_id=fy_id,
            new_fy_id=body.new_fy_id, actor_user_id=session.user_id,
            reason=body.reason, audit_repo=audit_repo)
    return {"opening_voucher": voucher_dict(opening) if opening else None}


# ---------------------------------------------------------------------------
# Opening balances of the company's first FY (plan 0010 K7 / K8)
# ---------------------------------------------------------------------------
class _OpeningDeps:
    def __init__(self, voucher_repo=Depends(get_voucher_repo),
                 numbering_repo=Depends(get_numbering_repo),
                 entry_repo=Depends(get_ledger_entry_repo),
                 voucher_type_repo=Depends(get_voucher_type_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 fy_repo=Depends(get_financial_year_repo),
                 period_repo=Depends(get_financial_period_repo),
                 stock_repo=Depends(get_stock_repo),
                 group_repo=Depends(get_account_group_repo),
                 party_repo=Depends(get_party_repo)):
        self.ports = opening_balances.OpeningPorts(
            posting=_posting_ports(voucher_repo, numbering_repo, entry_repo,
                                   voucher_type_repo, ledger_repo, fy_repo,
                                   period_repo, stock_repo),
            groups=group_repo, parties=party_repo)


@router.get("/financial-years/{fy_id}/opening-balances")
def get_opening_balances(fy_id: uuid.UUID, session: WriteCtx,
                         _perm=Depends(require_permission(authz.VOUCHERS_READ)),
                         deps_=Depends(_OpeningDeps)):
    """K7: the FY's opening balances, the difference line and editability."""
    try:
        return {"opening": opening_balances.get_opening(deps_.ports, fy_id)}
    except fy_close.FinancialYearNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.put("/financial-years/{fy_id}/opening-balances")
def put_opening_balances(fy_id: uuid.UUID, session: WriteCtx,
                         body: Dict[str, Any] = Body(...),
                         _perm=Depends(require_permission(authz.PERIODS_MANAGE)),
                         deps_=Depends(_OpeningDeps),
                         audit_repo=Depends(get_audit_log_repo)):
    """K8: replace the opening balances with the full desired set (cancel the
    live opening voucher + post a fresh one). Audited as ``opening.set``."""
    try:
        opening = opening_balances.set_opening(
            deps_.ports, fy_id, body, actor_user_id=session.user_id,
            audit_repo=audit_repo)
    except fy_close.FinancialYearNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except opening_balances.OpeningInputError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except (opening_balances.OpeningNotEditable, corrections.CorrectionError,
            posting.PostingError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"opening": opening}


@router.post("/financial-years/{fy_id}/lock")
def lock_financial_year(fy_id: uuid.UUID, body: FYLockIn, session: WriteCtx,
                        _perm=Depends(require_permission(authz.FY_FINALIZE)),
                        voucher_repo=Depends(get_voucher_repo),
                        numbering_repo=Depends(get_numbering_repo),
                        entry_repo=Depends(get_ledger_entry_repo),
                        voucher_type_repo=Depends(get_voucher_type_repo),
                        ledger_repo=Depends(get_ledger_repo),
                        fy_repo=Depends(get_financial_year_repo),
                        period_repo=Depends(get_financial_period_repo),
                        stock_repo=Depends(get_stock_repo),
                        audit_repo=Depends(get_audit_log_repo)):
    """Finally lock a closed FY. **Irreversible**: its months can no longer be
    unlocked nor its carried opening regenerated. ``confirm_label`` must equal
    the year's label. Audited as ``fy.lock`` with the reason."""
    fy = fy_repo.get(fy_id)
    if fy is None:                     # RLS hides other tenants → 404
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Financial year not found")
    if body.confirm_label != fy.label:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "confirm_label does not match the financial year's label")
    ports = _posting_ports(voucher_repo, numbering_repo, entry_repo,
                           voucher_type_repo, ledger_repo, fy_repo, period_repo,
                           stock_repo)
    with _fy_close_errors():
        locked = fy_close.lock_financial_year(
            ports=ports, fy_id=fy_id, actor_user_id=session.user_id,
            reason=body.reason, audit_repo=audit_repo)
    return {"financial_year": financial_year_dict(locked)}


# ---------------------------------------------------------------------------
# Reports — trial balance + ledger view (reports:read)
# ---------------------------------------------------------------------------
@router.get("/trial-balance")
def get_trial_balance(session: WriteCtx,
                      _perm=Depends(require_permission(authz.REPORTS_READ)),
                      entry_repo=Depends(get_ledger_entry_repo),
                      ledger_repo=Depends(get_ledger_repo),
                      group_repo=Depends(get_account_group_repo),
                      fy_id: uuid.UUID = Query(...),
                      as_of: Optional[str] = Query(None)):
    """The company trial balance for a FY (optionally as-of a date), computed
    strictly from the immutable journal. ``balanced`` asserts Dr total == Cr."""
    report = trial_balance.trial_balance(
        entry_repo=entry_repo, ledger_repo=ledger_repo,
        account_group_repo=group_repo, fy_id=fy_id,
        as_of=_parse_date(as_of, "as_of") if as_of else None)
    return {"trial_balance": trial_balance_dict(report)}


@router.get("/ledgers/{ledger_id}/entries")
def get_ledger_view(ledger_id: uuid.UUID, session: WriteCtx,
                    _perm=Depends(require_permission(authz.REPORTS_READ)),
                    entry_repo=Depends(get_ledger_entry_repo),
                    ledger_repo=Depends(get_ledger_repo),
                    group_repo=Depends(get_account_group_repo),
                    fy_id: Optional[uuid.UUID] = Query(None),
                    as_of: Optional[str] = Query(None)):
    """One ledger's posted entries (oldest first) + its closing net balance."""
    try:
        view = trial_balance.ledger_view(
            entry_repo=entry_repo, ledger_repo=ledger_repo,
            account_group_repo=group_repo, ledger_id=ledger_id, fy_id=fy_id,
            as_of=_parse_date(as_of, "as_of") if as_of else None)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ledger not found") from exc
    return {"ledger": ledger_view_dict(view)}
