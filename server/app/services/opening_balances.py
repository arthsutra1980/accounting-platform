"""Opening balances for a company's first financial year (plan 0010 BE7, K7/K8).

ADR-0028 (2): opening balances are an ``opening_balance`` voucher dated the FY
start, posted through the normal engine (balanced, numbered, immutable). Editing
cancels the live one (the ordinary corrections path) and posts a fresh one —
the same pattern as ``fy_close.regenerate_opening_balance``. Any Dr/Cr gap is
carried by the system **Opening Balance Difference** ledger (``OPENING_DIFF``).

Manual entry is allowed only for the company's **earliest** FY (later years get
their opening from FY close, ADR-0025 #6), only while it is ``open`` and its
first month is unlocked, and only for balance-sheet ledgers.

ORM-free (P3); runs inside the request's RLS-scoped transaction. Typed errors:
``OpeningInputError`` → 422, ``OpeningNotEditable`` → 409,
``fy_close.FinancialYearNotFound`` → 404.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence

from app.domain import coa, ledger_kind, periods as _p
from app.domain.money import ZERO, quantize_money, to_decimal
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.party_repo import PartyRepo
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput
from app.services import audit as _audit
from app.services import corrections, fy_close, posting, vouchers

ACTION_OPENING_SET = "opening.set"
NARRATION = "Opening balances"
CANCEL_REASON = "Opening balances edited"
NOT_EARLIEST = "Opening balances for this year come from closing the previous year"
_MAX_MONEY = Decimal("9999999999999999.99")
SOURCE_MANUAL = "manual"
SOURCE_STOCK = "stock_items"
STOCK_FROM_ITEMS = "Opening stock comes from stock items"


class OpeningInputError(ValueError):
    """A malformed opening-balance line (→ 422)."""


class OpeningNotEditable(ValueError):
    """The FY's opening balances cannot be edited now (→ 409, with the reason)."""


@dataclass(frozen=True)
class OpeningPorts:
    posting: corrections.PostingPorts
    groups: AccountGroupRepo
    parties: PartyRepo


def _money_str(value: Decimal) -> str:
    return str(quantize_money(value))


def _load_fy(ports: OpeningPorts, fy_id: uuid.UUID) -> dto.FinancialYear:
    fy = ports.posting.financial_year_repo.get(fy_id)
    if fy is None:
        raise fy_close.FinancialYearNotFound(f"financial year {fy_id} not found")
    return fy


def not_editable_reason(ports: OpeningPorts,
                        fy: dto.FinancialYear) -> Optional[str]:
    """None when the opening of ``fy`` may be edited, else the human reason."""
    fys = ports.posting.financial_year_repo.list_for_company(fy.company_id)
    earliest = min(fys, key=lambda f: f.start_date)
    if earliest.id != fy.id:
        return NOT_EARLIEST
    if fy.status != _p.FY_OPEN:
        return (f"{fy.label} is {fy.status}; its opening balances can no "
                f"longer be edited")
    first = ports.posting.period_repo.find(fy.id, 1)
    if first is not None and first.status == _p.PERIOD_LOCKED:
        _s, _e, label = _p.period_bounds(fy.start_date, fy.end_date, 1)
        return (f"The first month of {fy.label} ({label}) is locked; unlock it "
                f"to edit opening balances")
    return None


def _opening_vtype(ports: OpeningPorts, company_id: uuid.UUID) -> dto.VoucherType:
    vtype = ports.posting.voucher_type_repo.find_by_code(
        company_id, coa.CODE_OPENING_BALANCE)
    if vtype is None:
        raise OpeningNotEditable(
            "the Opening Balance voucher type is not set up for this company")
    return vtype


def _live(ports: OpeningPorts, fy: dto.FinancialYear) -> Optional[dto.Voucher]:
    vtype = ports.posting.voucher_type_repo.find_by_code(
        fy.company_id, coa.CODE_OPENING_BALANCE)
    if vtype is None:
        return None
    return fy_close.live_openings(
        ports.posting.voucher_repo.list_for_company(fy.company_id),
        vtype.id).get(fy.id)


def _ledger_facts(ports: OpeningPorts, company_id: uuid.UUID):
    groups = ledger_kind.by_id(ports.groups.list_for_company(company_id))
    parties = ledger_kind.by_id(ports.parties.list_for_company(company_id))
    ledgers = ledger_kind.by_id(
        ports.posting.ledger_repo.list_for_company(company_id))
    return ledgers, groups, parties


def get_opening(ports: OpeningPorts, fy_id: uuid.UUID) -> dict:
    """The K7 ``opening`` object for ``fy_id``."""
    fy = _load_fy(ports, fy_id)
    reason = not_editable_reason(ports, fy)
    live = _live(ports, fy)
    ledgers, groups, parties = _ledger_facts(ports, fy.company_id)
    diff_ledger = ports.posting.ledger_repo.find_by_code(
        fy.company_id, coa.CODE_OPENING_DIFF)
    diff_id = diff_ledger.id if diff_ledger is not None else None

    lines: List[dict] = []
    total_dr = total_cr = ZERO
    diff_dr = diff_cr = ZERO
    for ln in (live.lines if live is not None else []):
        if ln.ledger_id == diff_id:
            diff_dr += ln.debit
            diff_cr += ln.credit
            continue
        led = ledgers.get(ln.ledger_id)
        facts = ledger_kind.ledger_facts(led, groups, parties)
        lines.append({"ledger_id": str(ln.ledger_id), "ledger_name": led.name,
                      "kind": facts["kind"], "nature": facts["nature"],
                      "debit": _money_str(ln.debit),
                      "credit": _money_str(ln.credit),
                      "source": (SOURCE_STOCK if led.code == coa.CODE_STOCK_IN_HAND
                                 else SOURCE_MANUAL)})
        total_dr += ln.debit
        total_cr += ln.credit
    return {
        "fy_id": str(fy.id), "editable": reason is None,
        "reason_not_editable": reason,
        "voucher_id": str(live.id) if live is not None else None,
        "lines": lines,
        "total_debit": _money_str(total_dr), "total_credit": _money_str(total_cr),
        "difference": {
            "ledger_id": str(diff_id) if diff_id is not None else None,
            "ledger_name": (diff_ledger.name if diff_ledger is not None
                            else "Opening Balance Difference"),
            "debit": _money_str(diff_dr), "credit": _money_str(diff_cr)},
    }


def _amount(raw: Any, name: str, idx: int) -> Decimal:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return ZERO
    if isinstance(raw, (bool, float)) or not isinstance(raw, (str, int)):
        raise OpeningInputError(
            f"lines[{idx}].{name} must be a decimal string like \"50000.00\"")
    try:
        d = to_decimal(raw.strip() if isinstance(raw, str) else raw)
    except (InvalidOperation, ValueError) as exc:
        raise OpeningInputError(
            f"lines[{idx}].{name} is not a valid amount") from exc
    if not d.is_finite():
        raise OpeningInputError(f"lines[{idx}].{name} is not a valid amount")
    if d < ZERO:
        raise OpeningInputError(f"lines[{idx}].{name} must not be negative")
    if d != quantize_money(d):
        raise OpeningInputError(
            f"lines[{idx}].{name} must have at most 2 decimal places")
    if d > _MAX_MONEY:
        raise OpeningInputError(f"lines[{idx}].{name} is too large")
    return quantize_money(d)


def _parse_lines(raw_lines: Any, ports: OpeningPorts,
                 company_id: uuid.UUID) -> List[DraftLineInput]:
    """Validate the K8 body lines (no difference line yet)."""
    if not isinstance(raw_lines, list):
        raise OpeningInputError("lines must be a list")
    ledgers, groups, parties = _ledger_facts(ports, company_id)
    seen: set = set()
    out: List[DraftLineInput] = []
    for i, raw in enumerate(raw_lines):
        if not isinstance(raw, dict):
            raise OpeningInputError(f"lines[{i}] must be an object")
        try:
            lid = uuid.UUID(str(raw.get("ledger_id") or ""))
        except ValueError as exc:
            raise OpeningInputError(
                f"lines[{i}].ledger_id must be a ledger id") from exc
        led = ledgers.get(lid)
        if led is None or led.company_id != company_id:
            raise OpeningInputError(
                f"lines[{i}].ledger_id is not a ledger of this company")
        if lid in seen:
            raise OpeningInputError(
                f"{led.name!r} appears more than once; give one line per ledger")
        seen.add(lid)
        if led.code == coa.CODE_STOCK_IN_HAND:
            raise OpeningInputError(STOCK_FROM_ITEMS)
        if led.code == coa.CODE_OPENING_DIFF:
            raise OpeningInputError(
                f"{led.name!r} is filled in automatically with any difference; "
                f"leave it out")
        facts = ledger_kind.ledger_facts(led, groups, parties)
        if not _p.is_balance_sheet(facts["nature"]):
            raise OpeningInputError(
                f"{led.name!r} is an {facts['nature']} ledger; opening balances "
                f"are for balance-sheet ledgers (asset, liability, equity) only")
        debit = _amount(raw.get("debit"), "debit", i)
        credit = _amount(raw.get("credit"), "credit", i)
        if (debit > ZERO) == (credit > ZERO):
            raise OpeningInputError(
                f"{led.name!r}: give exactly one of debit or credit, greater "
                f"than 0")
        if facts["kind"] == ledger_kind.KIND_CASH and credit > ZERO:
            raise OpeningInputError("Cash cannot open in credit")
        out.append(DraftLineInput(ledger_id=lid, debit=debit, credit=credit))
    return out


def _with_difference(lines: List[DraftLineInput],
                     diff_id: uuid.UUID) -> List[DraftLineInput]:
    total_dr = sum((ln.debit for ln in lines), ZERO)
    total_cr = sum((ln.credit for ln in lines), ZERO)
    gap = quantize_money(total_dr - total_cr)
    if gap == ZERO:
        return lines
    diff = (DraftLineInput(ledger_id=diff_id, credit=gap) if gap > ZERO
            else DraftLineInput(ledger_id=diff_id, debit=-gap))
    return [*lines, diff]


def _key(lines: Sequence) -> list:
    return sorted((ln.ledger_id, quantize_money(ln.debit),
                   quantize_money(ln.credit)) for ln in lines)


def item_key(items: Sequence) -> list:
    """Opening item lines compared by (item, qty, value) — plan 0012 B3."""
    return sorted((x.stock_item_id, Decimal(x.qty).quantize(Decimal("0.001")),
                   quantize_money(x.value)) for x in items
                  if not getattr(x, "is_contra", False))


def live_items_as_input(live: Optional[dto.Voucher]) -> List[ItemLineInput]:
    """The live opening's item lines, re-entered as fresh originals."""
    if live is None:
        return []
    return [ItemLineInput(stock_item_id=x.stock_item_id, qty=x.qty,
                          unit=x.unit, rate=x.rate, value=x.value)
            for x in live.items if not x.is_contra]


def split_live(ports: OpeningPorts, fy: dto.FinancialYear,
               live: Optional[dto.Voucher]):
    """``(manual_lines, sih_line)`` of the live opening: the user's ledger lines
    (no difference, no Stock-in-Hand) and its STOCK_IN_HAND line (or None)."""
    led = ports.posting.ledger_repo
    diff = led.find_by_code(fy.company_id, coa.CODE_OPENING_DIFF)
    sih = led.find_by_code(fy.company_id, coa.CODE_STOCK_IN_HAND)
    manual, sih_line = [], None
    for ln in (live.lines if live is not None else []):
        if diff is not None and ln.ledger_id == diff.id:
            continue
        if sih is not None and ln.ledger_id == sih.id:
            sih_line = DraftLineInput(ledger_id=ln.ledger_id, debit=ln.debit,
                                      credit=ln.credit)
            continue
        manual.append(DraftLineInput(ledger_id=ln.ledger_id, debit=ln.debit,
                                     credit=ln.credit))
    return manual, sih_line


def repost(ports: OpeningPorts, fy: dto.FinancialYear,
           live: Optional[dto.Voucher], lines: List[DraftLineInput],
           items: List[ItemLineInput], *,
           actor_user_id: Optional[uuid.UUID]) -> Optional[dto.Voucher]:
    """Cancel the live opening (its contra copies the item lines) and post
    ``lines`` + ``items`` as the new one (nothing when both are empty)."""
    vtype = _opening_vtype(ports, fy.company_id)
    if live is not None:
        corrections.cancel_voucher(
            ports=ports.posting, voucher_id=live.id, reason=CANCEL_REASON,
            posted_by=actor_user_id, narration="Superseded opening balances")
    if not lines:
        return None
    draft = vouchers.create_draft(
        ports.posting.voucher_repo, org_id=fy.org_id,
        company_id=fy.company_id, fy_id=fy.id, voucher_type_id=vtype.id,
        date=fy.start_date, lines=lines,
        ledger_repo=ports.posting.ledger_repo,
        financial_year_repo=ports.posting.financial_year_repo,
        voucher_type_repo=ports.posting.voucher_type_repo,
        narration=NARRATION, created_by=actor_user_id, items=items,
        stock_repo=ports.posting.stock_repo)
    return posting.post_voucher(voucher_id=draft.id, posted_by=actor_user_id,
                                **ports.posting.as_kwargs())


def snapshot(v, lines, items) -> dict:
    """The ``opening.set`` audit snapshot: ledger lines + item lines."""
    return {"voucher_id": str(v.id) if v is not None else None,
            "lines": [{"ledger_id": str(x.ledger_id),
                       "debit": _money_str(x.debit),
                       "credit": _money_str(x.credit)} for x in lines],
            "items": [{"stock_item_id": str(x.stock_item_id),
                       "qty": str(x.qty), "value": _money_str(x.value)}
                      for x in items if not getattr(x, "is_contra", False)]}


def set_opening(ports: OpeningPorts, fy_id: uuid.UUID, body: Any, *,
                actor_user_id: Optional[uuid.UUID],
                audit_repo: Optional[AuditLogRepo] = None) -> dict:
    """K8: replace the FY's opening balances with ``body["lines"]`` (the full
    desired set). Returns the K7 object. Unchanged → no write, no audit."""
    fy = _load_fy(ports, fy_id)
    reason = not_editable_reason(ports, fy)
    if reason is not None:
        raise OpeningNotEditable(reason)
    if not isinstance(body, dict) or set(body) - {"lines"}:
        raise OpeningInputError('body must be {"lines": [...]}')
    lines = _parse_lines(body.get("lines", []), ports, fy.company_id)

    diff_ledger = ports.posting.ledger_repo.find_by_code(
        fy.company_id, coa.CODE_OPENING_DIFF)
    if diff_ledger is None:
        raise OpeningNotEditable(
            "the Opening Balance Difference ledger is not set up for this "
            "company")
    _opening_vtype(ports, fy.company_id)
    ports.posting.financial_year_repo.lock(fy.id)     # serialise re-posts
    live = _live(ports, fy)
    _manual, sih_line = split_live(ports, fy, live)
    desired = _with_difference(lines + ([sih_line] if sih_line else []),
                               diff_ledger.id)
    items = live_items_as_input(live)
    if (_key(live.lines if live is not None else []) == _key(desired)
            and item_key(live.items if live else []) == item_key(items)):
        return get_opening(ports, fy.id)

    posted = repost(ports, fy, live, desired, items,
                    actor_user_id=actor_user_id)
    if audit_repo is not None:
        audit_repo.record(
            org_id=fy.org_id, company_id=fy.company_id,
            actor_user_id=actor_user_id, entity_type=_audit.ENTITY_FY,
            entity_id=fy.id, action=ACTION_OPENING_SET,
            before=snapshot(live, live.lines if live is not None else [],
                            live.items if live is not None else []),
            after=snapshot(posted, desired, items))
    return get_opening(ports, fy.id)
