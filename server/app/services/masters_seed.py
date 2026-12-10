"""Seed a company's masters-lite chart of accounts (Phase C0.4–C0.6).

Orchestrates the repository ports (no ORM, no SQL here — P3) to lay down, for one
company, the default account-group tree, the system ledgers (stable codes), and
the seven default voucher types defined ORM-free in ``app.domain.coa``. Also
resolves per-rate nominal ledgers (Purchase/Sales GST {rate}%) find-or-create.

**Idempotent by construction:** every step is find-or-create (groups + nominals
by name, system ledgers by stable code, voucher types by code), so re-running
``seed_company_masters`` for a company that already has its masters creates no
duplicates and returns the same ids. The DB unique constraints are the backstop.

Runs under the active tenant's RLS context (the caller sets it), writing
``org_id`` + ``company_id`` on every row so the RLS ``WITH CHECK`` is satisfied.
"""
from __future__ import annotations

import uuid
from typing import Dict

from app.domain import coa
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.ledger_repo import LedgerRepo
from app.ports.voucher_type_repo import VoucherTypeRepo


def _ensure_groups(org_id: uuid.UUID, company_id: uuid.UUID,
                   groups: AccountGroupRepo) -> Dict[str, uuid.UUID]:
    """Find-or-create the default group tree; return name → id for all groups.

    ``DEFAULT_GROUPS`` is ordered parent-before-child, so a child's parent id is
    already in the map by the time we reach it.
    """
    name_to_id: Dict[str, uuid.UUID] = {}
    for spec in coa.DEFAULT_GROUPS:
        existing = groups.find_by_name(company_id, spec.name)
        if existing is not None:
            name_to_id[spec.name] = existing.id
            continue
        parent_id = name_to_id[spec.parent] if spec.parent else None
        created = groups.create(
            org_id=org_id, company_id=company_id, name=spec.name,
            nature=spec.nature, parent_id=parent_id, is_system=True)
        name_to_id[spec.name] = created.id
    return name_to_id


def _ensure_system_ledgers(org_id: uuid.UUID, company_id: uuid.UUID,
                           ledgers: LedgerRepo,
                           group_ids: Dict[str, uuid.UUID]) -> None:
    """Find-or-create each system ledger (resolved by its stable code)."""
    for spec in coa.SYSTEM_LEDGERS:
        if ledgers.find_by_code(company_id, spec.code) is not None:
            continue
        # A user ledger already holding the name would clash with the unique
        # (company, name) rule — keep theirs (same rule as the backfills).
        name = spec.name
        if ledgers.find_by_name(company_id, name) is not None:
            if spec.alt_name is None or ledgers.find_by_name(
                    company_id, spec.alt_name) is not None:
                continue
            name = spec.alt_name
        ledgers.create(
            org_id=org_id, company_id=company_id,
            account_group_id=group_ids[spec.group], name=name,
            code=spec.code, is_system=True)


def _ensure_voucher_types(org_id: uuid.UUID, company_id: uuid.UUID,
                          voucher_types: VoucherTypeRepo) -> None:
    """Find-or-create each default voucher type (resolved by its code)."""
    for spec in coa.DEFAULT_VOUCHER_TYPES:
        if voucher_types.find_by_code(company_id, spec.code) is not None:
            continue
        voucher_types.create(
            org_id=org_id, company_id=company_id, name=spec.name,
            code=spec.code, nature=spec.nature,
            number_prefix=spec.number_prefix, number_width=spec.number_width,
            is_system=True)


def seed_company_masters(*, org_id: uuid.UUID, company_id: uuid.UUID,
                         groups: AccountGroupRepo, ledgers: LedgerRepo,
                         voucher_types: VoucherTypeRepo) -> None:
    """Seed (idempotently) the full default CoA for one company: group tree →
    system ledgers → default voucher types. Safe to call on every company setup
    and to re-run (no duplicates)."""
    group_ids = _ensure_groups(org_id, company_id, groups)
    _ensure_system_ledgers(org_id, company_id, ledgers, group_ids)
    _ensure_voucher_types(org_id, company_id, voucher_types)


def _resolve_nominal(org_id: uuid.UUID, company_id: uuid.UUID,
                     groups: AccountGroupRepo, ledgers: LedgerRepo,
                     spec: coa.NominalSpec) -> dto.Ledger:
    """Find-or-create a per-rate nominal ledger under its parent group.

    Resolving the same rate twice returns the same ledger (C0.6). The parent
    group must already be seeded (``seed_company_masters``); if it is missing
    that is a programming error, surfaced loudly rather than papered over.
    """
    existing = ledgers.find_by_name(company_id, spec.name)
    if existing is not None:
        return existing
    group = groups.find_by_name(company_id, spec.group)
    if group is None:
        raise LookupError(
            f"account group {spec.group!r} is not seeded for this company; "
            f"run seed_company_masters first")
    return ledgers.create(
        org_id=org_id, company_id=company_id, account_group_id=group.id,
        name=spec.name, is_system=False)


def resolve_purchase_nominal(*, org_id: uuid.UUID, company_id: uuid.UUID,
                             rate: float, groups: AccountGroupRepo,
                             ledgers: LedgerRepo) -> dto.Ledger:
    """The "Purchase GST {rate}%" / "Purchase exempted" ledger, find-or-create."""
    return _resolve_nominal(org_id, company_id, groups, ledgers,
                            coa.purchase_nominal(rate))


def resolve_sales_nominal(*, org_id: uuid.UUID, company_id: uuid.UUID,
                          rate: float, groups: AccountGroupRepo,
                          ledgers: LedgerRepo) -> dto.Ledger:
    """The "Sales GST {rate}%" / "Sales exempted" ledger, find-or-create."""
    return _resolve_nominal(org_id, company_id, groups, ledgers,
                            coa.sales_nominal(rate))


def resolve_system_ledger(*, org_id: uuid.UUID, company_id: uuid.UUID,
                          code: str, groups: AccountGroupRepo,
                          ledgers: LedgerRepo) -> dto.Ledger:
    """Find-or-create an on-demand system ledger (plan 0018 E-C2: the RCM and
    cess heads) by its stable code. A non-system ledger already holding the
    name is never adopted: the system one takes ``alt_name`` ("<name> (GST)").
    Raises ``LookupError`` when both names are taken or the group is missing."""
    existing = ledgers.find_by_code(company_id, code)
    if existing is not None:
        return existing
    spec = coa.ON_DEMAND_LEDGERS[code]
    name = system_ledger_name(company_id, code, ledgers)
    if name is None:
        raise LookupError(
            f"ledgers named {spec.name!r} and {spec.alt_name!r} already "
            f"exist; rename one so the system ledger can be created")
    group = groups.find_by_name(company_id, spec.group)
    if group is None:
        raise LookupError(
            f"account group {spec.group!r} is not seeded for this company")
    return ledgers.create(
        org_id=org_id, company_id=company_id, account_group_id=group.id,
        name=name, code=code, is_system=True)


def system_ledger_name(company_id: uuid.UUID, code: str,
                       ledgers: LedgerRepo):
    """The name an on-demand system ledger will be created with (its own
    name, else "<name> (GST)" when a ledger already holds it; None when both
    are taken)."""
    spec = coa.ON_DEMAND_LEDGERS[code]
    for name in (spec.name, spec.alt_name):
        if ledgers.find_by_name(company_id, name) is None:
            return name
    return None
