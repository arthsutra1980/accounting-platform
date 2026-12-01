"""Ledger ``kind`` classification (plan 0009 contract C1, ADR-0027).

Pure (no ORM, P3): given a ledger, its account group and — for a party ledger —
its party, decide the ``kind`` the client uses to fill each picker on the New
entry page. The rule order is normative (contract C1) — first match wins:

  1. group ``Cash-in-Hand``                              → ``cash``
  2. group ``Bank Accounts``                             → ``bank``
  3. code ``SUNDRY_DEBTORS`` or party type ``customer``  → ``customer``
  4. code ``SUNDRY_CREDITORS`` or party type ``supplier``→ ``supplier``
  5. code starts with ``INPUT_`` / ``OUTPUT_``           → ``tax``
  6. code ``ROUND_OFF``                                  → ``other``
  7. group nature ``expense``                            → ``expense``
  8. group nature ``income``                             → ``income``
  9. otherwise                                           → ``other``
"""
from __future__ import annotations

from typing import Iterable, Mapping, Optional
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
KIND_OTHER = "other"
KINDS = (KIND_CASH, KIND_BANK, KIND_CUSTOMER, KIND_SUPPLIER, KIND_EXPENSE,
         KIND_INCOME, KIND_TAX, KIND_OTHER)


def ledger_kind(ledger: dto.Ledger, group: dto.AccountGroup,
                party: Optional[dto.Party] = None) -> str:
    """The C1 ``kind`` of ``ledger`` (``group`` is its account group; ``party``
    its linked party, if any)."""
    code = ledger.code or ""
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
    if code == coa.CODE_ROUND_OFF:
        return KIND_OTHER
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
    return {"group_name": group.name, "nature": group.nature,
            "kind": ledger_kind(ledger, group, party)}


def by_id(rows: Iterable) -> dict:
    """``{row.id: row}`` — helper for the one-query-per-table prefetch."""
    return {r.id: r for r in rows}
