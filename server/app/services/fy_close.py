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
from the updated closing balances (or does nothing if they are unchanged). Once the prior FY is finally ``locked``, the
opening is fixed and regeneration is refused.

Orchestrates ports only (ORM-free, P3); runs in the caller's one transaction.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional

from app.domain import coa, periods as _p
from app.domain import stock as sd
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.financial_year_repo import FinancialYearRepo
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput
from app.services import audit as _audit
from app.services import corrections, periods as period_svc, posting, vouchers
from app.services import stock_valuation


class CloseError(ValueError):
    """A FY cannot be closed / locked / its opening (re)generated (wrong state,
    or masters not seeded with Retained Earnings)."""


class FinancialYearNotFound(LookupError):
    """A named financial year does not exist in this company. Kept apart from
    ``CloseError`` so the API can answer 404 rather than 409."""


def _load_fy(fy_repo: FinancialYearRepo, fy_id: uuid.UUID) -> dto.FinancialYear:
    fy = fy_repo.get(fy_id)
    if fy is None:
        raise FinancialYearNotFound(f"financial year {fy_id} not found")
    return fy


def _load_fy_pair(fy_repo: FinancialYearRepo, prior_fy_id: uuid.UUID,
                  new_fy_id: uuid.UUID
                  ) -> tuple[dto.FinancialYear, dto.FinancialYear]:
    """Resolve both years BEFORE any state check, so a foreign id in either
    position reads as not-found whatever state the other year is in."""
    prior_fy = _load_fy(fy_repo, prior_fy_id)
    new_fy = _load_fy(fy_repo, new_fy_id)
    if new_fy.company_id != prior_fy.company_id:
        raise FinancialYearNotFound(f"financial year {new_fy_id} not found")
    return prior_fy, new_fy


def _require_following_year(prior_fy: dto.FinancialYear,
                            new_fy: dto.FinancialYear) -> None:
    """``new_fy`` must start the day after ``prior_fy`` ends — which also rules
    out their being the same year."""
    if new_fy.start_date != prior_fy.end_date + timedelta(days=1):
        raise CloseError(
            f"financial year {new_fy.label} does not immediately follow "
            f"{prior_fy.label}; opening balances carry into the next year only")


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


def stock_carry(prior_fy: dto.FinancialYear,
                ports: corrections.PostingPorts) -> dict:
    """Plan 0012 (amends ADR-0025 #6): what closing ``prior_fy`` carries as
    stock — per item with ``close_qty > 0`` at FY end an opening item line
    (qty = close_qty, value = close_value, authoritative); ``C`` = Σ values;
    ``O`` = the FY's STOCK_IN_HAND net; items with ``close_qty < 0`` are listed
    as not carried. Without a stock repo nothing is carried as stock."""
    out = {"items": [], "carried": ZERO, "opening": ZERO, "not_carried": [],
           "sih_id": None}
    sih = ports.ledger_repo.find_by_code(prior_fy.company_id,
                                         coa.CODE_STOCK_IN_HAND)
    if sih is None or ports.stock_repo is None:
        return out
    out["sih_id"] = sih.id
    for bal in ports.entry_repo.balances(prior_fy.id, ledger_ids=[sih.id]):
        out["opening"] += bal.net
    vals = stock_valuation.stock_valuation(ports.stock_repo, prior_fy,
                                           prior_fy.end_date)
    items = ports.stock_repo.get_items(vals)

    def by_name(row):
        return (items[row[0]].name.lower(), str(row[0]))

    for iid, v in sorted(stock_valuation.counted_items(vals), key=by_name):
        out["items"].append(ItemLineInput(
            stock_item_id=iid, qty=v.close_qty, unit=items[iid].unit,
            rate=(v.close_value / v.close_qty).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP),
            value=v.close_value))
        out["carried"] += v.close_value
    for iid, close_qty in sorted(stock_valuation.not_counted(vals),
                                 key=by_name):
        out["not_carried"].append({"stock_item_id": str(iid),
                                   "name": items[iid].name,
                                   "close_qty": sd.fmt_qty(close_qty)})
    return out


def stock_summary(prior_fy_id: uuid.UUID,
                  ports: corrections.PostingPorts) -> dict:
    """The S8 ``stock`` object of a close response."""
    fy = _load_fy(ports.financial_year_repo, prior_fy_id)
    c = stock_carry(fy, ports)
    return {"carried_value": sd.fmt_money(c["carried"]),
            "retained_earnings_adjustment": sd.fmt_money(
                c["carried"] - c["opening"]),
            "not_carried": c["not_carried"]}


def _opening_lines(prior_fy: dto.FinancialYear, ports: corrections.PostingPorts,
                   group_repo: AccountGroupRepo
                   ) -> tuple[list[DraftLineInput], list[ItemLineInput]]:
    """Derive the opening voucher's lines from ``prior_fy``'s closing balances:
    carry BS ledger nets, transfer the P&L net to Retained Earnings. Plan 0012:
    STOCK_IN_HAND is NOT carried generically — it opens at the closing stock
    value C (one item line per item in stock) and Retained Earnings takes the
    extra ``C − O`` (credit when positive). Balanced by construction."""
    nature_of = _nature_resolver(ports.ledger_repo, group_repo)
    retained_id = _retained_earnings_id(ports.ledger_repo, prior_fy.company_id)
    stock = stock_carry(prior_fy, ports)

    opening_net: Dict[uuid.UUID, Decimal] = {}
    pnl_net = ZERO
    for bal in ports.entry_repo.ledger_balances(prior_fy.id):
        if bal.ledger_id == stock["sih_id"]:
            continue                            # carried from stock items
        if _p.is_balance_sheet(nature_of(bal.ledger_id)):
            opening_net[bal.ledger_id] = \
                opening_net.get(bal.ledger_id, ZERO) + bal.net
        else:                                   # income / expense → do not carry
            pnl_net += bal.net
    # Route the accumulated P&L result into Retained Earnings (equity, carried).
    opening_net[retained_id] = opening_net.get(retained_id, ZERO) + pnl_net
    if stock["sih_id"] is not None:
        opening_net[stock["sih_id"]] = stock["carried"]
        opening_net[retained_id] -= stock["carried"] - stock["opening"]

    lines: list[DraftLineInput] = []
    for ledger_id, net in opening_net.items():
        net = quantize_money(net)
        if net == ZERO:
            continue
        if net > ZERO:
            lines.append(DraftLineInput(ledger_id=ledger_id, debit=net))
        else:
            lines.append(DraftLineInput(ledger_id=ledger_id, credit=-net))
    return lines, stock["items"]


def live_openings(all_vouchers: List[dto.Voucher],
                  opening_vtype_id: uuid.UUID) -> Dict[uuid.UUID, dto.Voucher]:
    """``{fy_id: live opening_balance voucher}`` over a company's vouchers. A
    cancellation contra of an opening is ALSO an opening_balance voucher; it is
    excluded (its id is the cancelled voucher's ``cancelled_by_voucher_id``)."""
    contra_ids = {v.cancelled_by_voucher_id for v in all_vouchers
                  if v.cancelled_by_voucher_id is not None}
    out: Dict[uuid.UUID, dto.Voucher] = {}
    for v in all_vouchers:
        if (v.voucher_type_id == opening_vtype_id and v.status == "posted"
                and v.id not in contra_ids and v.fy_id not in out):
            out[v.fy_id] = v
    return out


def _find_opening_voucher(ports: corrections.PostingPorts,
                          new_fy: dto.FinancialYear,
                          opening_vtype_id: uuid.UUID) -> Optional[dto.Voucher]:
    """The live (``posted``) opening_balance voucher already in ``new_fy``, if
    any — what regeneration must supersede (see ``live_openings``)."""
    return live_openings(
        ports.voucher_repo.list_for_company(new_fy.company_id),
        opening_vtype_id).get(new_fy.id)


def _opening_voucher_type_id(ports: corrections.PostingPorts,
                             company_id: uuid.UUID) -> uuid.UUID:
    vtype = ports.voucher_type_repo.find_by_code(
        company_id, coa.CODE_OPENING_BALANCE)
    if vtype is None:
        raise CloseError(
            "the Opening Balance voucher type is not seeded for this company")
    return vtype.id


def _generate_opening(*, ports: corrections.PostingPorts,
                      prior_fy: dto.FinancialYear, new_fy: dto.FinancialYear,
                      opening_vtype_id: uuid.UUID, lines: List[DraftLineInput],
                      posted_by: Optional[uuid.UUID],
                      posted_at: Optional[datetime],
                      items: Optional[List[ItemLineInput]] = None
                      ) -> Optional[dto.Voucher]:
    """Post the new FY's opening_balance voucher (dated new FY-start) from the
    ``_opening_lines`` of ``prior_fy``. Returns the posted voucher, or None if
    there is nothing to carry (an empty prior FY)."""
    if not lines:
        return None
    draft = vouchers.create_draft(
        ports.voucher_repo, org_id=new_fy.org_id, company_id=new_fy.company_id,
        fy_id=new_fy.id, voucher_type_id=opening_vtype_id,
        date=new_fy.start_date, lines=lines,
        ledger_repo=ports.ledger_repo,
        financial_year_repo=ports.financial_year_repo,
        voucher_type_repo=ports.voucher_type_repo,
        narration=f"Opening balances carried forward from FY {prior_fy.label}",
        created_by=posted_by, items=list(items or []),
        stock_repo=ports.stock_repo)
    return posting.post_voucher(voucher_id=draft.id, posted_by=posted_by,
                                posted_at=posted_at, **ports.as_kwargs())


def _same_lines(live: dto.Voucher, derived: List[DraftLineInput],
               derived_items: Optional[List[ItemLineInput]] = None) -> bool:
    """Whether the live opening already carries exactly the derived lines AND
    item lines (plan 0012 B3; order-independent; Decimal compare)."""
    def key(lines):
        return sorted((ln.ledger_id, ln.debit, ln.credit) for ln in lines)

    def ikey(items):
        return sorted((x.stock_item_id, x.qty, x.value) for x in items
                      if not getattr(x, "is_contra", False))
    return (key(live.lines) == key(derived)
            and ikey(live.items) == ikey(derived_items or []))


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

    Raises ``FinancialYearNotFound`` for an unknown / other-company FY, and
    ``CloseError`` if the prior FY is not ``open`` or ``new_fy`` does not start
    the day after it ends."""
    fy_repo = ports.financial_year_repo
    prior_fy, new_fy = _load_fy_pair(fy_repo, prior_fy_id, new_fy_id)
    if prior_fy.status != _p.FY_OPEN:
        raise CloseError(
            f"financial year {prior_fy.label} is {prior_fy.status!r}, not open; "
            f"it has already been closed")
    _require_following_year(prior_fy, new_fy)

    # Generate the opening voucher FIRST (reads the prior FY's closing balances),
    # then lock the prior FY — locking the prior periods does not touch the new
    # FY, where the opening voucher is posted.
    opening_vtype_id = _opening_voucher_type_id(ports, new_fy.company_id)
    lines, items = _opening_lines(prior_fy, ports, group_repo)
    opening = _generate_opening(
        ports=ports, prior_fy=prior_fy, new_fy=new_fy,
        opening_vtype_id=opening_vtype_id, lines=lines, items=items,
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
                               reason: Optional[str] = None,
                               posted_at: Optional[datetime] = None,
                               audit_repo: Optional[AuditLogRepo] = None
                               ) -> Optional[dto.Voucher]:
    """Re-derive the new FY's opening voucher after an authorised prior-period
    adjustment (C3.6). Allowed only while the prior FY is ``closed`` (not finally
    ``locked``): cancels the stale opening voucher (a same-dated contra in the
    still-open new FY) and posts a fresh one from the updated closing balances.
    Returns the live opening voucher (None if there is nothing to carry).

    If the live opening already matches the derived lines this is a **no-op**:
    nothing is posted, no number is used and no audit row is written. Otherwise
    one ``fy.opening.regenerate`` row records the change and its ``reason``.

    Raises ``FinancialYearNotFound`` for an unknown / other-company FY, and
    ``CloseError`` if the prior FY is finally ``locked`` (opening is then fixed)
    or not yet ``closed``, or if ``new_fy`` does not start the day after it
    ends (anything else would post a second copy of the balances)."""
    prior_fy, new_fy = _load_fy_pair(
        ports.financial_year_repo, prior_fy_id, new_fy_id)
    if prior_fy.status == _p.FY_LOCKED:
        raise CloseError(
            f"financial year {prior_fy.label} is finally locked; its opening "
            f"balances are fixed and cannot be regenerated (ADR-0025 #6)")
    if prior_fy.status != _p.FY_CLOSED:
        raise CloseError(
            f"financial year {prior_fy.label} is {prior_fy.status!r}; opening "
            f"balances exist only after close")
    _require_following_year(prior_fy, new_fy)

    opening_vtype_id = _opening_voucher_type_id(ports, new_fy.company_id)
    lines, items = _opening_lines(prior_fy, ports, group_repo)
    stale = _find_opening_voucher(ports, new_fy, opening_vtype_id)
    if (not lines) if stale is None else _same_lines(stale, lines, items):
        return stale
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
        ports=ports, prior_fy=prior_fy, new_fy=new_fy,
        opening_vtype_id=opening_vtype_id, lines=lines, items=items,
        posted_by=actor_user_id, posted_at=posted_at)
    if audit_repo is not None:
        audit_repo.record(
            org_id=new_fy.org_id, company_id=new_fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_FY,
            entity_id=prior_fy.id, action=_audit.ACTION_FY_OPENING_REGEN,
            before={"opening_voucher_id":
                    None if stale is None else str(stale.id)},
            after={"opening_voucher_id":
                   None if opening is None else str(opening.id)},
            reason=reason)
    return opening


def lock_financial_year(*, ports: corrections.PostingPorts, fy_id: uuid.UUID,
                        actor_user_id: Optional[uuid.UUID] = None,
                        reason: Optional[str] = None,
                        audit_repo: Optional[AuditLogRepo] = None
                        ) -> dto.FinancialYear:
    """Finally lock a ``closed`` FY (C3.6): its periods stay locked and its
    opening balances become fixed (regeneration/unlock refused thereafter).
    When ``audit_repo`` is given, writes one ``fy.lock`` audit row (C4.3)
    carrying ``reason``. Raises ``FinancialYearNotFound`` for an unknown FY and
    ``CloseError`` if the FY is not ``closed``."""
    fy_repo = ports.financial_year_repo
    fy = _load_fy(fy_repo, fy_id)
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
            before=_audit.fy_snapshot(fy), after=_audit.fy_snapshot(locked),
            reason=reason)
    return locked
