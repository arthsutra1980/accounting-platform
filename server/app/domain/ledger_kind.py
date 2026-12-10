"""Ledger ``kind`` classification (plan 0009 contract C1 v2 = plan 0010 K11).

Pure (no ORM, P3): given a ledger, its account group and — for a party ledger —
its party, decide the ``kind`` the client uses to fill each picker on the New
entry page. The rule order is normative (contract C1) — first match wins:

  1. group ``Cash-in-Hand``                              → ``cash``
  2. group ``Bank Accounts``                             → ``bank``
  3. code ``SUNDRY_DEBTORS`` or party type ``customer``  → ``customer``
  4. code ``SUNDRY_CREDITORS`` or party type ``supplier``→ ``supplier``
  5. code starts with ``INPUT_`` / ``OUTPUT_``           → ``tax``
  5a. code ``STOCK_IN_HAND``                             → ``stock`` (plan 0012)
  6. code ``ROUND_OFF``                                  → ``other``
  7. code ``OPENING_DIFF``                               → ``other``
  8. group ``Purchase Accounts`` or a descendant         → ``purchase``
  9. group ``Sales Accounts`` or a descendant            → ``sales``
 10. group nature ``expense``                            → ``expense``
 11. group nature ``income``                             → ``income``
 12. otherwise                                           → ``other``

Rules 8–9 (plan 0010 K11, ADR-0028 (4)) keep trading nominals such as
"Purchase GST 18%" out of the Payment "An expense" picker.
"""
from __future__ import annotations

from typing import Callable, Iterable, Mapping, Optional, Sequence
import uuid

from app.ports import dto

from . import coa

KIND_CASH = "cash"
KIND_BANK = "bank"
KIND_CUSTOMER = "customer"
KIND_SUPPLIER = "supplier"
KIND_EXPENSE = "expense"
KIND_INCOME = "income"
KIND_TAX = "tax"
KIND_PURCHASE = "purchase"
KIND_SALES = "sales"
KIND_OTHER = "other"
KIND_STOCK = "stock"
KINDS = (KIND_CASH, KIND_BANK, KIND_CUSTOMER, KIND_SUPPLIER, KIND_EXPENSE,
         KIND_INCOME, KIND_TAX, KIND_PURCHASE, KIND_SALES, KIND_OTHER,
         KIND_STOCK)


def group_lineage(group: dto.AccountGroup,
                  get: Callable[[uuid.UUID], Optional[dto.AccountGroup]]
                  ) -> tuple[str, ...]:
    """Names of ``group`` and all its ancestors (self first). ``get`` looks a
    group up by id (a dict's ``.get`` or a repo's ``get``). Cycle-safe."""
    names: list[str] = []
    seen: set = set()
    g: Optional[dto.AccountGroup] = group
    while g is not None and g.id not in seen:
        seen.add(g.id)
        names.append(g.name)
        g = get(g.parent_id) if g.parent_id else None
    return tuple(names)


def is_under(lineage: Sequence[str], group_name: str) -> bool:
    """True when ``group_name`` is the group itself or one of its ancestors."""
    return group_name in lineage


def ledger_kind(ledger: dto.Ledger, group: dto.AccountGroup,
                party: Optional[dto.Party] = None,
                lineage: Optional[Sequence[str]] = None) -> str:
    """The C1 ``kind`` of ``ledger`` (``group`` is its account group; ``party``
    its linked party, if any; ``lineage`` the names of ``group`` and its
    ancestors — defaults to just ``group``'s own name)."""
    code = ledger.code or ""
    lineage = tuple(lineage) if lineage is not None else (group.name,)
    party_type = party.party_type if party is not None else None
    if group.name == coa.GRP_CASH_IN_HAND:
        return KIND_CASH
    if group.name == coa.GRP_BANK_ACCOUNTS:
        return KIND_BANK
    if code == coa.CODE_SUNDRY_DEBTORS or party_type == "customer":
        return KIND_CUSTOMER
    if code == coa.CODE_SUNDRY_CREDITORS or party_type == "supplier":
        return KIND_SUPPLIER
    if code.startswith("INPUT_") or code.startswith("OUTPUT_"):
        return KIND_TAX
    if code == coa.CODE_STOCK_IN_HAND:
        return KIND_STOCK
    if code in (coa.CODE_ROUND_OFF, coa.CODE_OPENING_DIFF):
        return KIND_OTHER
    if is_under(lineage, coa.GRP_PURCHASE):
        return KIND_PURCHASE
    if is_under(lineage, coa.GRP_SALES):
        return KIND_SALES
    if group.nature == coa.NATURE_EXPENSE:
        return KIND_EXPENSE
    if group.nature == coa.NATURE_INCOME:
        return KIND_INCOME
    return KIND_OTHER


def ledger_facts(ledger: dto.Ledger,
                 groups: Mapping[uuid.UUID, dto.AccountGroup],
                 parties: Mapping[uuid.UUID, dto.Party]) -> dict:
    """The three additive C1 fields for one ledger, from prefetched maps."""
    group = groups[ledger.account_group_id]
    party = parties.get(ledger.party_id) if ledger.party_id else None
    lineage = group_lineage(group, groups.get)
    return {"group_name": group.name, "nature": group.nature,
            "kind": ledger_kind(ledger, group, party, lineage),
            # plan 0018 E-C4: the supplier's reverse-charge default
            "reverse_charge_default": bool(
                getattr(party, "reverse_charge_default", False))}


def by_id(rows: Iterable) -> dict:
    """``{row.id: row}`` — helper for the one-query-per-table prefetch."""
    return {r.id: r for r in rows}
