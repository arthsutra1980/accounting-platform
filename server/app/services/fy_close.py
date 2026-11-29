"""Financial-year close + opening-balance carry-forward (Phase C3.5–C3.6).

FY close (ADR-0025 #6):
  1. **Lock all 12 periods** of the closing FY and mark it ``closed``.
  2. **Carry balance-sheet ledgers forward** (asset/liability/equity): each
     ledger's closing balance becomes its opening balance in the new FY, written
     as a special **``opening_balance`` voucher** dated the new FY-start — so
     opening balances live in the same immutable journal as everything else.
  3. **Close P&L to retained earnings**: the net of all income/expense ledgers is
     transferred to the Retained Earnings ledger (equity) and the P&L ledgers get
     **no** opening line, so they start the new FY at 0.

The opening voucher is posted through the ordinary posting engine, so it is
balanced, numbered and immutable like any other. It balances by construction:
over a FY every entry nets to 0, so (Σ balance-sheet nets) + (Σ P&L nets) = 0 —
carrying the BS nets and routing the P&L net to retained earnings yields a set of
lines whose signed sum is 0.

**Opening is derived + regenerable** (C3.6): while the prior FY is ``closed`` (not
yet finally ``locked``), an authorised prior-period adjustment can re-derive the
opening voucher — ``regenerate_opening_balance`` cancels the stale opening voucher
(a same-dated contra in the new FY, which is still open) and posts a fresh one
from the updated closing balances. Once the prior FY is finally ``locked``, the
opening is fixed and regeneration is refused.

Orchestrates ports only (ORM-free, P3); runs in the caller's one transaction.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Dict, Optional

from app.domain import coa, periods as _p
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.voucher_repo import DraftLineInput
from app.services import audit as _audit
from app.services import corrections, periods as period_svc, posting, vouchers


class CloseError(ValueError):
    """A FY cannot be closed / opening cannot be (re)generated (unknown FY, wrong
    state, or masters not seeded with Retained Earnings)."""


def _nature_resolver(ledger_repo, group_repo: AccountGroupRepo):
    """A cached ledger_id → account-group nature lookup."""
    group_nature: Dict[uuid.UUID, str] = {}
    ledger_group: Dict[uuid.UUID, uuid.UUID] = {}

    def nature_of(ledger_id: uuid.UUID) -> str:
        if ledger_id not in ledger_group:
            led = ledger_repo.get(ledger_id)
            if led is None:
                raise CloseError(f"ledger {ledger_id} not found during close")
            ledger_group[ledger_id] = led.account_group_id
        gid = ledger_group[ledger_id]
        if gid not in group_nature:
            grp = group_repo.get(gid)
            if grp is None:
                raise CloseError(f"account group {gid} not found during close")
            group_nature[gid] = grp.nature
        return group_nature[gid]

    return nature_of


def _retained_earnings_id(ledger_repo, company_id: uuid.UUID) -> uuid.UUID:
    led = ledger_repo.find_by_code(company_id, coa.CODE_RETAINED_EARNINGS)
    if led is None:
        raise CloseError(
            "the Retained Earnings system ledger is not seeded for this company; "
            "run seed_company_masters before closing a financial year")
    return led.id


def _opening_lines(prior_fy: dto.FinancialYear, ports: corrections.PostingPorts,
                   group_repo: AccountGroupRepo) -> list[DraftLineInput]:
    """Derive the opening voucher's lines from ``prior_fy``'s closing balances:
    carry BS ledger nets, transfer the P&L net to Retained Earnings."""
    nature_of = _nature_resolver(ports.ledger_repo, group_repo)
    retained_id = _retained_earnings_id(ports.ledger_repo, prior_fy.company_id)

    opening_net: Dict[uuid.UUID, Decimal] = {}
    pnl_net = ZERO
    for bal in ports.entry_repo.ledger_balances(prior_fy.id):
        if _p.is_balance_sheet(nature_of(bal.ledger_id)):
            opening_net[bal.ledger_id] = \
                opening_net.get(bal.ledger_id, ZERO) + bal.net
        else:                                   # income / expense → do not carry
            pnl_net += bal.net
    # Route the accumulated P&L result into Retained Earnings (equity, carried).
    opening_net[retained_id] = opening_net.get(retained_id, ZERO) + pnl_net

    lines: list[DraftLineInput] = []
    for ledger_id, net in opening_net.items():
        net = quantize_money(net)
        if net == ZERO:
            continue
        if net > ZERO:
            lines.append(DraftLineInput(ledger_id=ledger_id, debit=net))
        else:
            lines.append(DraftLineInput(ledger_id=ledger_id, credit=-net))
    return lines


def _find_opening_voucher(ports: corrections.PostingPorts,
                          new_fy: dto.FinancialYear,
                          opening_vtype_id: uuid.UUID) -> Optional[dto.Voucher]:
    """The live (``posted``) opening_balance voucher already in ``new_fy``, if
    any — what regeneration must supersede. A prior regeneration leaves a
    *cancellation contra* that is ALSO an opening_balance voucher; it is excluded
    here (its id is referenced by the cancelled voucher's
    ``cancelled_by_voucher_id``), so only the current live opening is returned."""
    all_v = ports.voucher_repo.list_for_company(new_fy.company_id)
    contra_ids = {v.cancelled_by_voucher_id for v in all_v
                  if v.cancelled_by_voucher_id is not None}
    for v in all_v:
        if (v.fy_id == new_fy.id and v.voucher_type_id == opening_vtype_id
                and v.status == "posted" and v.id not in contra_ids):
            return v
    return None


def _generate_opening(*, ports: corrections.PostingPorts,
                      group_repo: AccountGroupRepo,
                      prior_fy: dto.FinancialYear, new_fy: dto.FinancialYear,
                      posted_by: Optional[uuid.UUID],
                      posted_at: Optional[datetime]) -> Optional[dto.Voucher]:
    """Build + post the new FY's opening_balance voucher (dated new FY-start).
    Returns the posted voucher, or None if there is nothing to carry (an empty
    prior FY)."""
    opening_vtype = ports.voucher_type_repo.find_by_code(
        new_fy.company_id, coa.CODE_OPENING_BALANCE)
    if opening_vtype is None:
        raise CloseError(
            "the Opening Balance voucher type is not seeded for this company")
    lines = _opening_lines(prior_fy, ports, group_repo)
    if not lines:
        return None
    draft = vouchers.create_draft(
        ports.voucher_repo, org_id=new_fy.org_id, company_id=new_fy.company_id,
        fy_id=new_fy.id, voucher_type_id=opening_vtype.id,
        date=new_fy.start_date, lines=lines,
        ledger_repo=ports.ledger_repo,
        financial_year_repo=ports.financial_year_repo,
        voucher_type_repo=ports.voucher_type_repo,
        narration=f"Opening balances carried forward from FY {prior_fy.label}",
        created_by=posted_by)
    return posting.post_voucher(voucher_id=draft.id, posted_by=posted_by,
                                posted_at=posted_at, **ports.as_kwargs())


def close_financial_year(*, ports: corrections.PostingPorts,
                         group_repo: AccountGroupRepo,
                         prior_fy_id: uuid.UUID, new_fy_id: uuid.UUID,
                         actor_user_id: Optional[uuid.UUID] = None,
                         posted_at: Optional[datetime] = None,
                         audit_repo: Optional[AuditLogRepo] = None
                         ) -> Optional[dto.Voucher]:
    """Close ``prior_fy`` and open ``new_fy`` (C3.5). Locks all 12 of the prior
    FY's periods, marks it ``closed``, and generates the new FY's opening_balance
    voucher from the prior FY's balance-sheet closing balances (P&L → Retained
    Earnings). ``new_fy`` must already exist with its 12 periods (create it via
    ``periods.create_financial_year``). Returns the opening voucher (or None for
    an empty prior FY).

    Raises ``CloseError`` if the prior FY is unknown or not ``open``."""
    fy_repo = ports.financial_year_repo
    prior_fy = fy_repo.get(prior_fy_id)
    if prior_fy is None:
        raise CloseError(f"financial year {prior_fy_id} not found")
    if prior_fy.status != _p.FY_OPEN:
        raise CloseError(
            f"financial year {prior_fy.label} is {prior_fy.status!r}, not open; "
            f"it has already been closed")
    new_fy = fy_repo.get(new_fy_id)
    if new_fy is None:
        raise CloseError(f"financial year {new_fy_id} not found")
    if new_fy.company_id != prior_fy.company_id:
        raise CloseError("prior and new financial years are different companies")

    # Generate the opening voucher FIRST (reads the prior FY's closing balances),
    # then lock the prior FY — locking the prior periods does not touch the new
    # FY, where the opening voucher is posted.
    opening = _generate_opening(
        ports=ports, group_repo=group_repo, prior_fy=prior_fy, new_fy=new_fy,
        posted_by=actor_user_id, posted_at=posted_at)

    # Lock all 12 periods of the prior FY (seed defensively if any are missing).
    period_svc.seed_periods(period_repo=ports.period_repo, fy=prior_fy)
    for period in ports.period_repo.list_for_fy(prior_fy.id):
        if period.status != _p.PERIOD_LOCKED:
            ports.period_repo.set_status(
                period.id, status=_p.PERIOD_LOCKED, locked_by=actor_user_id,
                locked_at=posted_at or datetime.now())
    closed = fy_repo.set_status(prior_fy.id, _p.FY_CLOSED)
    if audit_repo is not None:
        after = _audit.fy_snapshot(closed)
        after["opening_voucher_id"] = None if opening is None else str(opening.id)
        audit_repo.record(
            org_id=prior_fy.org_id, company_id=prior_fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_FY,
            entity_id=prior_fy.id, action=_audit.ACTION_FY_CLOSE,
            before=_audit.fy_snapshot(prior_fy), after=after)
    return opening


def regenerate_opening_balance(*, ports: corrections.PostingPorts,
                               group_repo: AccountGroupRepo,
                               prior_fy_id: uuid.UUID, new_fy_id: uuid.UUID,
                               actor_user_id: Optional[uuid.UUID] = None,
                               posted_at: Optional[datetime] = None,
                               audit_repo: Optional[AuditLogRepo] = None
                               ) -> Optional[dto.Voucher]:
    """Re-derive the new FY's opening voucher after an authorised prior-period
    adjustment (C3.6). Allowed only while the prior FY is ``closed`` (not finally
    ``locked``): cancels the stale opening voucher (a same-dated contra in the
    still-open new FY) and posts a fresh one from the updated closing balances.

    Raises ``CloseError`` if the prior FY is finally ``locked`` (opening is then
    fixed) or not yet ``closed``."""
    fy_repo = ports.financial_year_repo
    prior_fy = fy_repo.get(prior_fy_id)
    if prior_fy is None:
        raise CloseError(f"financial year {prior_fy_id} not found")
    if prior_fy.status == _p.FY_LOCKED:
        raise CloseError(
            f"financial year {prior_fy.label} is finally locked; its opening "
            f"balances are fixed and cannot be regenerated (ADR-0025 #6)")
    if prior_fy.status != _p.FY_CLOSED:
        raise CloseError(
            f"financial year {prior_fy.label} is {prior_fy.status!r}; opening "
            f"balances exist only after close")
    new_fy = fy_repo.get(new_fy_id)
    if new_fy is None:
        raise CloseError(f"financial year {new_fy_id} not found")

    opening_vtype = ports.voucher_type_repo.find_by_code(
        new_fy.company_id, coa.CODE_OPENING_BALANCE)
    assert opening_vtype is not None
    stale = _find_opening_voucher(ports, new_fy, opening_vtype.id)
    if stale is not None:
        # Cancel the stale opening (same-dated contra, nets to 0); the new FY is
        # open so this is allowed. No audit_repo — the regenerate action records
        # the single audit row below, not the internal cancel.
        corrections.cancel_voucher(
            ports=ports, voucher_id=stale.id, posted_by=actor_user_id,
            posted_at=posted_at,
            reason=f"Opening balances superseded (FY {prior_fy.label})",
            narration=f"Superseded opening balances (FY {prior_fy.label})")

    opening = _generate_opening(
        ports=ports, group_repo=group_repo, prior_fy=prior_fy, new_fy=new_fy,
        posted_by=actor_user_id, posted_at=posted_at)
    if audit_repo is not None:
        audit_repo.record(
            org_id=new_fy.org_id, company_id=new_fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_FY,
            entity_id=prior_fy.id, action=_audit.ACTION_FY_OPENING_REGEN,
            before=None,
            after={"opening_voucher_id":
                   None if opening is None else str(opening.id)})
    return opening


def lock_financial_year(*, ports: corrections.PostingPorts, fy_id: uuid.UUID,
                        actor_user_id: Optional[uuid.UUID] = None,
                        audit_repo: Optional[AuditLogRepo] = None
                        ) -> dto.FinancialYear:
    """Finally lock a ``closed`` FY (C3.6): its periods stay locked and its
    opening balances become fixed (regeneration/unlock refused thereafter).
    When ``audit_repo`` is given, writes one ``fy.lock`` audit row (C4.3).
    Raises ``CloseError`` if the FY is not ``closed``."""
    fy_repo = ports.financial_year_repo
    fy = fy_repo.get(fy_id)
    if fy is None:
        raise CloseError(f"financial year {fy_id} not found")
    if fy.status != _p.FY_CLOSED:
        raise CloseError(
            f"financial year {fy.label} is {fy.status!r}; only a closed FY can "
            f"be finally locked")
    locked = fy_repo.set_status(fy.id, _p.FY_LOCKED)
    if audit_repo is not None:
        audit_repo.record(
            org_id=fy.org_id, company_id=fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_FY,
            entity_id=fy.id, action=_audit.ACTION_FY_LOCK,
            before=_audit.fy_snapshot(fy), after=_audit.fy_snapshot(locked))
    return locked
