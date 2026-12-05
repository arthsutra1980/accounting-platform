"""Account-group reads and writes (plan 0015 B1, contract G1–G4, ADR-0035).

A user group always has a parent, so every ledger's *root* group stays a seeded
one and the P&L / Balance Sheet mapping is unaffected. Built-in groups are
found by name elsewhere (``coa.GRP_*``), so they are never renamed, moved or
deleted. A group's ``nature`` is always its parent's.

ORM-free (P3). Every write first locks the company row, which serialises group
writes within a company: the name and cycle checks cannot race each other.
Errors are the masters ones, so the routes map them the same way.
"""
from __future__ import annotations

import uuid
from collections import Counter
from typing import Dict, List, Optional, Set

from app.domain import coa
from app.domain import party_fields as pf
from app.ports import dto
from app.ports.account_group_repo import (AccountGroupInUse, AccountGroupRepo,
                                          DuplicateAccountGroupName)
from app.ports.ledger_repo import LedgerRepo
from app.services import ledger_balances as lb
from app.services.masters import (MastersConflict, MastersInputError,
                                  MastersNotFound, parse_body)

ENTITY_ACCOUNT_GROUP = "account_group"
ACTION_CREATE = "account_group.create"
ACTION_UPDATE = "account_group.update"
ACTION_DELETE = "account_group.delete"

NAME_MAX_LEN = 128

# A ledger's cash/bank kind is read from its *direct* group name,
# Stock-in-Hand holds one system ledger, and the Sundry groups hold parties
# only (ADR-0036): none of them can have sub-groups.
LOCKED_CHILDREN = frozenset(
    (coa.GRP_CASH_IN_HAND, coa.GRP_BANK_ACCOUNTS, coa.GRP_STOCK_IN_HAND,
     coa.GRP_SUNDRY_DEBTORS, coa.GRP_SUNDRY_CREDITORS))

MSG_NO_PARENT = "Choose a parent group; top-level groups are built in"
MSG_BUILT_IN = "Built-in groups can't be renamed, moved or deleted"
MSG_CYCLE = "A group can't move under itself"
MSG_NOT_EMPTY = "Move or delete its ledgers and sub-groups first"


def _taken(name: str) -> MastersConflict:
    return MastersConflict(f"A group named '{name}' already exists")


def _used_message(name: str) -> str:
    return f"{name} has posted entries under it; it can't be moved"


# --- tree helpers -----------------------------------------------------------------
def subtree_ids(groups: List[dto.AccountGroup],
                root_id: uuid.UUID) -> Set[uuid.UUID]:
    """``root_id`` and every descendant (a walk: a company's groups are few)."""
    children: Dict[uuid.UUID, List[uuid.UUID]] = {}
    for g in groups:
        if g.parent_id:
            children.setdefault(g.parent_id, []).append(g.id)
    seen: Set[uuid.UUID] = set()
    todo = [root_id]
    while todo:
        gid = todo.pop()
        if gid not in seen:
            seen.add(gid)
            todo.extend(children.get(gid, ()))
    return seen


# --- G1 ---------------------------------------------------------------------------
def group_rows(company_id: uuid.UUID, *, groups: AccountGroupRepo,
               ledgers: LedgerRepo) -> List[dict]:
    """The G1 rows, in ``list_for_company`` order. Three queries in all: the
    groups, the ledgers and their usage."""
    rows = groups.list_for_company(company_id)
    all_ledgers = ledgers.list_for_company(company_id)
    use = lb.usage(ledgers, company_id)
    ledger_count = Counter(x.account_group_id for x in all_ledgers)
    child_count = Counter(g.parent_id for g in rows if g.parent_id)
    parent_of = {g.id: g.parent_id for g in rows}

    used: Set[uuid.UUID] = set()
    for x in all_ledgers:
        if x.id in use and use[x.id].has_entries:
            gid = x.account_group_id
            while gid is not None and gid not in used:
                used.add(gid)
                gid = parent_of.get(gid)

    return [{
        "id": str(g.id),
        "parent_id": str(g.parent_id) if g.parent_id else None,
        "name": g.name, "nature": g.nature, "is_system": g.is_system,
        "ledger_count": ledger_count[g.id], "child_count": child_count[g.id],
        "used": g.id in used, "locked_children": g.name in LOCKED_CHILDREN,
    } for g in rows]


def _row(group_id: uuid.UUID, company_id: uuid.UUID, *,
         groups: AccountGroupRepo, ledgers: LedgerRepo) -> dict:
    return next(r for r in group_rows(company_id, groups=groups, ledgers=ledgers)
                if r["id"] == str(group_id))


# --- validation -------------------------------------------------------------------
def _clean_name(raw: str) -> str:
    try:
        return pf.clean_name(raw, max_len=NAME_MAX_LEN)
    except pf.FieldError as exc:
        raise MastersInputError(str(exc)) from exc


def _name_free(rows: List[dto.AccountGroup], name: str,
               group_id: Optional[uuid.UUID] = None) -> None:
    for g in rows:
        if g.id != group_id and pf.same_name(g.name, name):
            raise _taken(g.name)


def _find(rows: List[dto.AccountGroup],
          group_id: uuid.UUID) -> dto.AccountGroup:
    for g in rows:
        if g.id == group_id:
            return g
    raise MastersNotFound("Account group not found")


def _parent(rows: List[dto.AccountGroup], raw: str) -> dto.AccountGroup:
    if not raw.strip():
        raise MastersInputError(MSG_NO_PARENT)
    try:
        parent_id = uuid.UUID(raw.strip())
    except ValueError as exc:
        raise MastersInputError("parent_id must be a UUID") from exc
    return _find(rows, parent_id)


def _can_hold_sub_groups(parent: dto.AccountGroup) -> None:
    if parent.name in LOCKED_CHILDREN:
        raise MastersInputError(f"{parent.name} can't have sub-groups")


def _snapshot(g: dto.AccountGroup) -> dict:
    return {"name": g.name, "nature": g.nature,
            "parent_id": str(g.parent_id) if g.parent_id else None}


# --- G2 ---------------------------------------------------------------------------
def create_group(body, *, org_id: uuid.UUID, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: AccountGroupRepo,
                 ledgers: LedgerRepo, audit_repo) -> dict:
    fields = parse_body(body, ("name", "parent_id"))
    name = _clean_name(fields.get("name", ""))
    groups.lock_company(company_id)
    rows = groups.list_for_company(company_id)
    parent = _parent(rows, fields.get("parent_id", ""))
    _can_hold_sub_groups(parent)
    _name_free(rows, name)
    try:
        g = groups.create(org_id=org_id, company_id=company_id, name=name,
                          nature=parent.nature, parent_id=parent.id,
                          is_system=False)
    except DuplicateAccountGroupName as exc:
        raise _taken(name) from exc
    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_ACCOUNT_GROUP, entity_id=g.id, action=ACTION_CREATE,
        after=_snapshot(g))
    return _row(g.id, company_id, groups=groups, ledgers=ledgers)


# --- G3 ---------------------------------------------------------------------------
def update_group(group_id: uuid.UUID, body, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: AccountGroupRepo,
                 ledgers: LedgerRepo, audit_repo) -> dict:
    """Rename and/or move. A move is allowed only while nothing under the group
    is posted, and re-natures the whole subtree."""
    fields = parse_body(body, ("name", "parent_id"))
    groups.lock_company(company_id)
    rows = groups.list_for_company(company_id)
    group = _find(rows, group_id)
    if group.is_system:
        raise MastersConflict(MSG_BUILT_IN)

    changes: dict = {}
    if "name" in fields and fields["name"].strip() != group.name:
        name = _clean_name(fields["name"])
        _name_free(rows, name, group.id)
        changes["name"] = name

    new_parent = None
    subtree = subtree_ids(rows, group.id)
    if "parent_id" in fields:
        parent = _parent(rows, fields["parent_id"])
        if parent.id != group.parent_id:
            if parent.id in subtree:
                raise MastersInputError(MSG_CYCLE)
            _can_hold_sub_groups(parent)
            new_parent = parent
            changes["parent_id"] = parent.id

    if not changes:
        return _row(group.id, company_id, groups=groups, ledgers=ledgers)

    if new_parent is not None:
        # lock the subtree's ledgers so a posting can't land during the move
        ids = sorted(x.id for x in ledgers.list_for_company(company_id)
                     if x.account_group_id in subtree)
        for ledger_id in ids:
            ledgers.lock(ledger_id)
        if ids and any(u.has_entries for u in
                       lb.usage(ledgers, company_id, ledger_ids=ids).values()):
            raise MastersConflict(_used_message(group.name))
    try:
        updated = groups.update(group.id, **changes)
    except DuplicateAccountGroupName as exc:
        raise _taken(changes["name"]) from exc
    if new_parent is not None:
        groups.set_nature(subtree, new_parent.nature)
        updated = groups.get(group.id)
    audit_repo.record(
        org_id=group.org_id, company_id=company_id,
        actor_user_id=actor_user_id, entity_type=ENTITY_ACCOUNT_GROUP,
        entity_id=group.id, action=ACTION_UPDATE, before=_snapshot(group),
        after=_snapshot(updated))
    return _row(group.id, company_id, groups=groups, ledgers=ledgers)


# --- G4 ---------------------------------------------------------------------------
def delete_group(group_id: uuid.UUID, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], groups: AccountGroupRepo,
                 ledgers: LedgerRepo, audit_repo) -> None:
    groups.lock_company(company_id)
    rows = groups.list_for_company(company_id)
    group = _find(rows, group_id)
    if group.is_system:
        raise MastersConflict(MSG_BUILT_IN)
    if (any(g.parent_id == group.id for g in rows)
            or any(x.account_group_id == group.id
                   for x in ledgers.list_for_company(company_id))):
        raise MastersConflict(MSG_NOT_EMPTY)
    try:
        groups.delete(group.id)
    except AccountGroupInUse as exc:          # a ledger landed meanwhile
        raise MastersConflict(MSG_NOT_EMPTY) from exc
    audit_repo.record(
        org_id=group.org_id, company_id=company_id,
        actor_user_id=actor_user_id, entity_type=ENTITY_ACCOUNT_GROUP,
        entity_id=group.id, action=ACTION_DELETE, before=_snapshot(group))
