"""Stock items master (S2–S4) + opening stock (S6) — plan 0012 BE4.

* Items: create / edit / delete-while-unused under ``masters:write``. Names are
  stored normalised (``app.domain.stock.normalize_name``) and unique per
  company case-insensitively (DB index); unit changes and deletes lock the item
  ``FOR UPDATE`` so they serialise with posts (which lock ``FOR SHARE``).
* Opening stock: the FULL set of the **earliest** FY's opening item lines,
  saved as one re-post of that FY's opening voucher through the K8 machinery
  (ledger lines kept; item lines + the STOCK_IN_HAND line = Σ values replaced).

Every id is resolved with ``company_item`` — another company's id is 404. Errors:
``StockInputError`` (domain) → 422, ``StockConflict`` → 409, ``StockNotFound``
→ 404. ORM-free (P3); runs in the request's RLS-scoped transaction.
"""
from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, List, Optional

from app.domain import coa
from app.domain import stock as sd
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.company_repo import CompanyRepo
from app.ports.stock_group_repo import StockGroupRepo
from app.ports.stock_mapping_repo import StockMappingRepo
from app.ports.stock_repo import (DuplicateStockItemName, ItemLineInput,
                                  StockItemInUse, StockRepo)
from app.ports.voucher_repo import DraftLineInput
from app.services import opening_balances as ob

ENTITY_STOCK_ITEM = "stock_item"
ACTION_CREATE = "stock_item.create"
ACTION_UPDATE = "stock_item.update"
ACTION_DELETE = "stock_item.delete"

STOCK_OFF = "Stock is turned off for this company"
UNIT_LOCKED = "Unit can't change after the item is used"
ITEM_NOT_FOUND = "Stock item not found"
GROUP_UNKNOWN = "group_id must be a stock group of this company"
_FIELDS = ("name", "gst_rate", "unit", "hsn_sac", "reorder_level", "group_id",
           "cess_rate")


class StockConflict(ValueError):
    """→ 409."""


class StockNotFound(LookupError):
    """→ 404."""


StockInputError = sd.StockInputError


# --- helpers -----------------------------------------------------------------
def company_item(stock_repo: StockRepo, company_id: uuid.UUID,
                 item_id: Any) -> dto.StockItem:
    """The item ``item_id`` of ``company_id`` — anything else (malformed id,
    RLS-hidden, another company's) is ``StockNotFound``."""
    try:
        iid = item_id if isinstance(item_id, uuid.UUID) else uuid.UUID(
            str(item_id))
    except ValueError as exc:
        raise StockNotFound(ITEM_NOT_FOUND) from exc
    item = stock_repo.get_item(iid)
    if item is None or item.company_id != company_id:
        raise StockNotFound(ITEM_NOT_FOUND)
    return item


def _clash(stock_repo: StockRepo, company_id: uuid.UUID, name: str) -> str:
    stored = next((x.name for x in stock_repo.list_items(company_id)
                   if x.name.lower() == name.lower()), name)
    return f'A stock item named "{stored}" already exists'


def _body(body: Any) -> dict:
    if not isinstance(body, dict):
        raise StockInputError("body must be a JSON object")
    unknown = sorted(set(body) - set(_FIELDS))
    if unknown:
        raise StockInputError(f"unknown field(s): {', '.join(unknown)}")
    return body


def _snapshot(item: dto.StockItem) -> dict:
    return {"name": item.name, "unit": item.unit, "hsn_sac": item.hsn_sac,
            "group_id": str(item.group_id) if item.group_id else None,
            "gst_rate": sd.fmt_gst(item.gst_rate),
            "cess_rate": sd.fmt_gst(item.cess_rate),
            "reorder_level": (sd.fmt_qty(item.reorder_level)
                              if item.reorder_level is not None else None)}


def _audit(audit_repo: Optional[AuditLogRepo], item: dto.StockItem,
           action: str, actor: Optional[uuid.UUID], before=None, after=None):
    if audit_repo is not None:
        audit_repo.record(
            org_id=item.org_id, company_id=item.company_id,
            actor_user_id=actor, entity_type=ENTITY_STOCK_ITEM,
            entity_id=item.id, action=action, before=before, after=after)


def _group(group_repo: Optional[StockGroupRepo], company_id: uuid.UUID,
           raw: Any) -> tuple:
    """``(all groups, the one named by raw)``; takes the company lock so the
    group cannot be deleted before this item is saved."""
    if group_repo is not None:
        group_repo.lock_company(company_id)
        rows = group_repo.list_for_company(company_id)
        for g in rows:
            if str(g.id) == str(raw):
                return rows, g
    raise StockInputError(GROUP_UNKNOWN)


# --- S2 / S3 / S4 ----------------------------------------------------------------
def create_item(*, stock_repo: StockRepo, company_repo: CompanyRepo,
                org_id: uuid.UUID, company_id: uuid.UUID, body: Any,
                actor_user_id: Optional[uuid.UUID],
                audit_repo: Optional[AuditLogRepo] = None,
                group_repo: Optional[StockGroupRepo] = None) -> dto.StockItem:
    company = company_repo.get(company_id)
    if company is not None and not company.stock_enabled:
        raise StockConflict(STOCK_OFF)
    b = _body(body)
    name = sd.normalize_name(b.get("name"))
    group_id = None
    if b.get("group_id") is not None:
        rows, group = _group(group_repo, company_id, b["group_id"])
        group_id = group.id
        # D-B1: copy the group's defaults into keys the body leaves out
        b = {**sd.group_defaults(rows, group), **b}
    if "gst_rate" not in b:
        raise StockInputError("gst_rate is required")
    fields = dict(
        name=name, gst_rate=sd.parse_gst_rate(b.get("gst_rate")),
        unit=sd.parse_unit(b.get("unit")), hsn_sac=sd.parse_hsn(b.get("hsn_sac")),
        reorder_level=sd.parse_reorder(b.get("reorder_level")),
        group_id=group_id, cess_rate=sd.parse_cess_rate(b.get("cess_rate")))
    try:
        item = stock_repo.create_item(org_id=org_id, company_id=company_id,
                                      created_by=actor_user_id, **fields)
    except DuplicateStockItemName as exc:
        raise StockConflict(_clash(stock_repo, company_id, name)) from exc
    _audit(audit_repo, item, ACTION_CREATE, actor_user_id,
           after=_snapshot(item))
    return item


def update_item(*, stock_repo: StockRepo, company_id: uuid.UUID,
                item_id: Any, body: Any, actor_user_id: Optional[uuid.UUID],
                audit_repo: Optional[AuditLogRepo] = None,
                group_repo: Optional[StockGroupRepo] = None) -> dto.StockItem:
    item = company_item(stock_repo, company_id, item_id)
    b = _body(body)
    parsers = {"name": sd.normalize_name, "gst_rate": sd.parse_gst_rate,
               "unit": sd.parse_unit, "hsn_sac": sd.parse_hsn,
               "reorder_level": sd.parse_reorder,
               "cess_rate": sd.parse_cess_rate}
    if "name" in b and b["name"] is None or "gst_rate" in b and b["gst_rate"] is None:
        raise StockInputError("name and gst_rate cannot be removed")
    if "unit" in b and b["unit"] is None:
        raise StockInputError("unit cannot be removed")
    parsed = {k: parsers[k](v) for k, v in b.items() if k != "group_id"}
    if "group_id" in b:                       # a new group never re-copies
        parsed["group_id"] = (
            None if b["group_id"] is None
            else _group(group_repo, company_id, b["group_id"])[1].id)
    changes = {k: v for k, v in parsed.items() if getattr(item, k) != v}
    if "name" in changes and changes["name"] == item.name:
        changes.pop("name")
    if not changes:
        return item
    if "unit" in changes:
        stock_repo.lock_items([item.id], exclusive=True)
        if stock_repo.used_item_ids(company_id, [item.id]):
            raise StockConflict(UNIT_LOCKED)
    try:
        updated = stock_repo.update_item(item.id, changes)
    except DuplicateStockItemName as exc:
        raise StockConflict(_clash(stock_repo, company_id,
                                   changes["name"])) from exc
    _audit(audit_repo, updated, ACTION_UPDATE, actor_user_id,
           before=_snapshot(item), after=_snapshot(updated))
    return updated


def delete_item(*, stock_repo: StockRepo, company_id: uuid.UUID,
                item_id: Any, actor_user_id: Optional[uuid.UUID],
                audit_repo: Optional[AuditLogRepo] = None,
                mapping_repo: Optional[StockMappingRepo] = None) -> None:
    item = company_item(stock_repo, company_id, item_id)
    stock_repo.lock_items([item.id], exclusive=True)
    in_use = StockConflict(f'"{item.name}" is used in vouchers')
    if stock_repo.used_item_ids(company_id, [item.id]):
        raise in_use
    # The item's mappings are removed by the DB (ON DELETE CASCADE); list them
    # first so the one audit row says what went with it (plan 0012b T7).
    gone = mapping_repo.list_for_item(item.id) if mapping_repo else []
    try:
        stock_repo.delete_item(item.id)
    except StockItemInUse as exc:
        raise in_use from exc
    before = _snapshot(item)
    if gone:
        before["mappings"] = [{"id": str(x.id), "description_key":
                               x.description_key, "party_id": str(x.party_id)
                               if x.party_id else None} for x in gone]
    _audit(audit_repo, item, ACTION_DELETE, actor_user_id, before=before)


# --- S6 opening stock ------------------------------------------------------------
def earliest_fy(ports: ob.OpeningPorts,
                company_id: uuid.UUID) -> dto.FinancialYear:
    fys = ports.posting.financial_year_repo.list_for_company(company_id)
    if not fys:
        raise StockConflict("This company has no financial year yet")
    return min(fys, key=lambda f: f.start_date)


def _rate(qty: Decimal, value: Decimal) -> Decimal:
    return (value / qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def get_opening_stock(ports: ob.OpeningPorts, stock_repo: StockRepo,
                      company_id: uuid.UUID) -> dict:
    fy = earliest_fy(ports, company_id)
    reason = ob.not_editable_reason(ports, fy)
    live = ob._live(ports, fy)
    rows = [x for x in (live.items if live is not None else [])
            if not x.is_contra]
    names = stock_repo.get_items([x.stock_item_id for x in rows])
    lines, total = [], ZERO
    for x in rows:
        it = names.get(x.stock_item_id)
        lines.append({"stock_item_id": str(x.stock_item_id),
                      "name": it.name if it else x.item_name,
                      "unit": it.unit if it else x.unit,
                      "qty": sd.fmt_qty(x.qty), "value": sd.fmt_money(x.value),
                      "rate": sd.fmt_rate(_rate(x.qty, x.value))})
        total += x.value
    return {"fy_id": str(fy.id), "fy_label": fy.label,
            "editable": reason is None, "reason_not_editable": reason,
            "lines": lines, "total_value": sd.fmt_money(total)}


def _parse_opening_lines(body: Any, stock_repo: StockRepo,
                         company_id: uuid.UUID) -> List[ItemLineInput]:
    if not isinstance(body, dict) or set(body) - {"lines"}:
        raise StockInputError('body must be {"lines": [...]}')
    raw = body.get("lines", [])
    if not isinstance(raw, list):
        raise StockInputError("lines must be a list")
    seen: set = set()
    out: List[ItemLineInput] = []
    for i, ln in enumerate(raw):
        if not isinstance(ln, dict):
            raise StockInputError(f"lines[{i}] must be an object")
        unknown = sorted(set(ln) - {"stock_item_id", "qty", "value"})
        if unknown:
            raise StockInputError(
                f"lines[{i}]: unknown field(s): {', '.join(unknown)}")
        item = company_item(stock_repo, company_id, ln.get("stock_item_id"))
        if item.id in seen:
            raise StockInputError(
                f'"{item.name}" appears more than once; give one line per item')
        seen.add(item.id)
        qty = sd.parse_qty(ln.get("qty"), f"lines[{i}].qty")
        value = sd.parse_value(ln.get("value"), f"lines[{i}].value")
        out.append(ItemLineInput(stock_item_id=item.id, qty=qty,
                                 unit=item.unit, rate=_rate(qty, value),
                                 value=value))
    return out


def set_opening_stock(ports: ob.OpeningPorts, stock_repo: StockRepo,
                      company_id: uuid.UUID, body: Any, *,
                      actor_user_id: Optional[uuid.UUID],
                      audit_repo: Optional[AuditLogRepo] = None) -> dict:
    """S6 PUT: replace the earliest FY's opening item lines with the full set.
    One re-post of the opening voucher; unchanged → no write, no audit."""
    fy = earliest_fy(ports, company_id)
    reason = ob.not_editable_reason(ports, fy)
    if reason is not None:
        raise StockConflict(reason)
    items = _parse_opening_lines(body, stock_repo, company_id)
    led = ports.posting.ledger_repo
    sih = led.find_by_code(company_id, coa.CODE_STOCK_IN_HAND)
    diff = led.find_by_code(company_id, coa.CODE_OPENING_DIFF)
    if sih is None or diff is None:
        raise StockConflict(
            "the Stock-in-Hand / Opening Balance Difference ledgers are not "
            "set up for this company")
    ob._opening_vtype(ports, company_id)
    ports.posting.financial_year_repo.lock(fy.id)        # serialise PUTs
    live = ob._live(ports, fy)
    manual, _old_sih = ob.split_live(ports, fy, live)
    total = quantize_money(sum((x.value for x in items), ZERO))
    sih_lines = [DraftLineInput(ledger_id=sih.id, debit=total)] if total else []
    desired = ob._with_difference(manual + sih_lines, diff.id)
    live_items = live.items if live is not None else []
    if (ob._key(live.lines if live is not None else []) == ob._key(desired)
            and ob.item_key(live_items) == ob.item_key(items)):
        return get_opening_stock(ports, stock_repo, company_id)
    if items and not desired:
        raise StockInputError(
            "Opening stock with a zero total value needs at least one other "
            "opening balance; give the items a value")
    posted = ob.repost(ports, fy, live, desired, items,
                       actor_user_id=actor_user_id)
    if audit_repo is not None:
        audit_repo.record(
            org_id=fy.org_id, company_id=fy.company_id,
            actor_user_id=actor_user_id, entity_type="financial_year",
            entity_id=fy.id, action=ob.ACTION_OPENING_SET,
            before=ob.snapshot(live, live.lines if live else [], live_items),
            after=ob.snapshot(posted, desired, items))
    return get_opening_stock(ports, stock_repo, company_id)
