"""Stock groups (plan 0015 B3, contract SG1–SG4, ADR-0035).

A tree of item groups with default HSN / GST rate. The defaults are **copied**
into an item when it is created (D-B1, ``domain.stock.group_defaults``);
editing a group never changes an existing item.

ORM-free (P3). Writes first lock the company row, so the cycle and delete
checks cannot race another group write. Errors are the stock-item ones.
"""
from __future__ import annotations

import uuid
from collections import Counter
from decimal import Decimal
from typing import Any, List, Optional, Set

from app.domain import stock as sd
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.company_repo import CompanyRepo
from app.ports.stock_group_repo import (DuplicateStockGroupName,
                                        StockGroupInUse, StockGroupRepo)
from app.services.account_groups import subtree_ids
from app.services.stock_items import (STOCK_OFF, StockConflict,
                                      StockInputError, StockNotFound)

ENTITY_STOCK_GROUP = "stock_group"
ACTION_CREATE = "stock_group.create"
ACTION_UPDATE = "stock_group.update"
ACTION_DELETE = "stock_group.delete"

GROUP_NOT_FOUND = "Stock group not found"
PARENT_UNKNOWN = "parent_id must be a stock group of this company"
MSG_CYCLE = "A group can't move under itself"
MSG_NOT_EMPTY = "Move its items and sub-groups out first"
_FIELDS = ("name", "parent_id", "hsn_sac", "gst_rate", "cess_rate")


# --- lookups ----------------------------------------------------------------------
def _as_uuid(raw: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        return None


def find_in(rows: List[dto.StockGroup], raw: Any) -> Optional[dto.StockGroup]:
    wanted = _as_uuid(raw)
    return next((g for g in rows if g.id == wanted), None)


def _own(rows: List[dto.StockGroup], raw: Any) -> dto.StockGroup:
    group = find_in(rows, raw)
    if group is None:
        raise StockNotFound(GROUP_NOT_FOUND)
    return group


def subtree(groups: StockGroupRepo, company_id: uuid.UUID,
            group_id: Any) -> Set[uuid.UUID]:
    """The group and its descendants (the S1 ``group_id`` filter)."""
    rows = groups.list_for_company(company_id)
    return subtree_ids(rows, _own(rows, group_id).id)


# --- SG1 --------------------------------------------------------------------------
def group_rows(company_id: uuid.UUID, groups: StockGroupRepo) -> List[dict]:
    """The SG1 rows, ordered by name; counts are direct. Two queries."""
    rows = groups.list_for_company(company_id)
    items = groups.item_counts(company_id)
    children = Counter(g.parent_id for g in rows if g.parent_id)
    return [{
        "id": str(g.id),
        "parent_id": str(g.parent_id) if g.parent_id else None,
        "name": g.name, "hsn_sac": g.hsn_sac,
        "gst_rate": sd.fmt_gst(g.gst_rate),
        "cess_rate": sd.fmt_gst(g.cess_rate),             # plan 0018 E-C4
        "item_count": items.get(g.id, 0), "child_count": children[g.id],
    } for g in rows]


def _row(group_id: uuid.UUID, company_id: uuid.UUID,
         groups: StockGroupRepo) -> dict:
    return next(r for r in group_rows(company_id, groups)
                if r["id"] == str(group_id))


# --- parsing ----------------------------------------------------------------------
def _body(body: Any) -> dict:
    if not isinstance(body, dict):
        raise StockInputError("body must be a JSON object")
    unknown = sorted(set(body) - set(_FIELDS))
    if unknown:
        raise StockInputError(f"unknown field(s): {', '.join(unknown)}")
    return body


def _rate(raw: Any) -> Optional[Decimal]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return sd.parse_gst_rate(raw)


def _parent_id(rows: List[dto.StockGroup], raw: Any) -> Optional[uuid.UUID]:
    if raw is None:
        return None
    parent = find_in(rows, raw)
    if parent is None:
        raise StockInputError(PARENT_UNKNOWN)
    return parent.id


def _clash(rows: List[dto.StockGroup], name: str) -> StockConflict:
    stored = next((g.name for g in rows if g.name.lower() == name.lower()),
                  name)
    return StockConflict(f'A stock group named "{stored}" already exists')


def _snapshot(g: dto.StockGroup) -> dict:
    return {"name": g.name,
            "parent_id": str(g.parent_id) if g.parent_id else None,
            "hsn_sac": g.hsn_sac, "gst_rate": sd.fmt_gst(g.gst_rate),
            "cess_rate": sd.fmt_gst(g.cess_rate)}


def _audit(audit_repo: AuditLogRepo, g: dto.StockGroup, action: str,
           actor: Optional[uuid.UUID], before=None, after=None) -> None:
    audit_repo.record(
        org_id=g.org_id, company_id=g.company_id, actor_user_id=actor,
        entity_type=ENTITY_STOCK_GROUP, entity_id=g.id, action=action,
        before=before, after=after)


# --- SG2 --------------------------------------------------------------------------
def create_group(body: Any, *, org_id: uuid.UUID, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: StockGroupRepo,
                 company_repo: CompanyRepo, audit_repo: AuditLogRepo) -> dict:
    company = company_repo.get(company_id)
    if company is not None and not company.stock_enabled:
        raise StockConflict(STOCK_OFF)
    b = _body(body)
    name = sd.normalize_name(b.get("name"))
    hsn, rate = sd.parse_hsn(b.get("hsn_sac")), _rate(b.get("gst_rate"))
    groups.lock_company(company_id)
    rows = groups.list_for_company(company_id)
    try:
        g = groups.create(
            org_id=org_id, company_id=company_id,
            parent_id=_parent_id(rows, b.get("parent_id")), name=name,
            hsn_sac=hsn, gst_rate=rate, created_by=actor_user_id,
            cess_rate=sd.parse_cess_rate(b.get("cess_rate")))
    except DuplicateStockGroupName as exc:
        raise _clash(rows, name) from exc
    _audit(audit_repo, g, ACTION_CREATE, actor_user_id, after=_snapshot(g))
    return _row(g.id, company_id, groups)


# --- SG3 --------------------------------------------------------------------------
def update_group(group_id: Any, body: Any, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: StockGroupRepo,
                 audit_repo: AuditLogRepo) -> dict:
    """Changed keys only; null clears ``hsn_sac`` / ``gst_rate`` / the parent.
    Existing items are never touched (D-B1)."""
    groups.lock_company(company_id)
    rows = groups.list_for_company(company_id)
    group = _own(rows, group_id)
    b = _body(body)
    parsed: dict = {}
    if "name" in b:
        parsed["name"] = sd.normalize_name(b["name"])
    if "hsn_sac" in b:
        parsed["hsn_sac"] = sd.parse_hsn(b["hsn_sac"])
    if "gst_rate" in b:
        parsed["gst_rate"] = _rate(b["gst_rate"])
    if "cess_rate" in b:
        parsed["cess_rate"] = sd.parse_cess_rate(b["cess_rate"])
    if "parent_id" in b:
        parsed["parent_id"] = _parent_id(rows, b["parent_id"])
    changes = {k: v for k, v in parsed.items() if getattr(group, k) != v}
    if not changes:
        return _row(group.id, company_id, groups)
    if changes.get("parent_id") in subtree_ids(rows, group.id):
        raise StockInputError(MSG_CYCLE)
    try:
        updated = groups.update(group.id, changes)
    except DuplicateStockGroupName as exc:
        raise _clash(rows, changes["name"]) from exc
    _audit(audit_repo, updated, ACTION_UPDATE, actor_user_id,
           before=_snapshot(group), after=_snapshot(updated))
    return _row(group.id, company_id, groups)


# --- SG4 --------------------------------------------------------------------------
def delete_group(group_id: Any, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: StockGroupRepo,
                 audit_repo: AuditLogRepo) -> None:
    groups.lock_company(company_id)
    group = _own(groups.list_for_company(company_id), group_id)
    try:
        groups.delete(group.id)          # the RESTRICT keys refuse a used one
    except StockGroupInUse as exc:
        raise StockConflict(MSG_NOT_EMPTY) from exc
    _audit(audit_repo, group, ACTION_DELETE, actor_user_id,
           before=_snapshot(group))
