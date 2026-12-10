"""Create a ledger from the New entry page (plan 0009 BE4, contract C3).

Four kinds, each with a fixed placement (ADR-0027):

  * ``bank``     → group ``Bank Accounts``
  * ``expense``  → the given ``account_group_id`` (must be an expense-nature
                   group of this company) or ``Indirect Expenses``
  * ``customer`` / ``supplier`` → a ``parties`` row (``party_type`` = kind) and
                   its ledger, with ``party_id`` set, under the same group as the
                   ``SUNDRY_DEBTORS`` / ``SUNDRY_CREDITORS`` control ledger (the
                   Sundry Debtors / Sundry Creditors sub-group, ADR-0036) —
                   mirroring the inbox bridge's ``_party_control_ledger``.

ORM-free (P3): orchestrates the repository ports; runs inside the request's
RLS-scoped transaction. Errors are typed so the route maps them to HTTP:
``LedgerInputError`` → 422, ``LedgerNameTaken`` → 409, ``GroupNotFound`` → 404.
One ``audit_logs`` row (``ledger.create``) per created ledger.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from app.domain import coa
from app.domain import party_fields as pf
from app.domain.ledger_kind import group_lineage
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.ledger_repo import DuplicateLedgerName, LedgerRepo
from app.ports.party_repo import (DuplicatePartyGstin, DuplicatePartyName,
                                  PartyRepo)

ENTITY_LEDGER = "ledger"
ACTION_LEDGER_CREATE = "ledger.create"

CREATABLE_KINDS = ("bank", "expense", "customer", "supplier")
MAX_NAME_LEN = pf.NAME_MAX_LEN


class LedgerInputError(ValueError):
    """Malformed create-ledger input (→ 422)."""


class LedgerNameTaken(ValueError):
    """A ledger with this name (case-insensitive, trimmed) exists (→ 409)."""


class PartyGstinTaken(LedgerNameTaken):
    """Another party of the company already has this GSTIN (→ 409)."""


def gstin_taken_message(gstin: str, holder: str) -> str:
    return f"GSTIN {gstin} is already used by '{holder}'"


class GroupNotFound(LookupError):
    """``account_group_id`` is not a group of this company (→ 404)."""


@dataclass(frozen=True)
class NewLedger:
    kind: Optional[str]
    name: Optional[str]
    account_group_id: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    # Masters party create (plan 0011 M5); C3 never sends these.
    pan: Optional[str] = None
    address: Optional[str] = None
    pincode: Optional[str] = None
    registration_type: Optional[str] = None
    # plan 0018 E-C4: suppliers only (ignored for customers)
    reverse_charge_default: Optional[bool] = None


def _party_extras(body: NewLedger, gstin: Optional[str]) -> dict:
    """PAN / address / PIN / registration type for a new party (blanks →
    None; registration defaults from the GSTIN)."""
    try:
        return {"pan": pf.clean_pan(body.pan) or None,
                "address": (body.address or "").strip() or None,
                "pincode": pf.clean_pincode(body.pincode) or None,
                "registration_type": pf.party_registration(
                    gstin or "", body.registration_type)}
    except pf.FieldError as exc:
        raise LedgerInputError(str(exc)) from exc


def _clean_name(name: Optional[str]) -> str:
    try:
        return pf.clean_name(name, max_len=MAX_NAME_LEN)
    except pf.FieldError as exc:
        raise LedgerInputError(str(exc)) from exc


def _party_identity(gstin: Optional[str],
                    state_code: Optional[str]) -> tuple[Optional[str], str]:
    """(normalised gstin or None, state_code) for a customer/supplier."""
    try:
        g = pf.normalise_gstin(gstin)
        if g:
            pf.check_gstin(g)
            return g, pf.gstin_state(g)
        sc = (state_code or "").strip()
        if not sc:
            raise LedgerInputError(
                "state_code is required for a party without a gstin")
        return None, pf.check_state_code(sc)
    except pf.FieldError as exc:
        raise LedgerInputError(str(exc)) from exc


def _require_group(groups: AccountGroupRepo, company_id: uuid.UUID,
                   name: str) -> dto.AccountGroup:
    g = groups.find_by_name(company_id, name)
    if g is None:
        raise LookupError(
            f"account group {name!r} is not seeded for this company")
    return g


def _expense_group(groups: AccountGroupRepo, company_id: uuid.UUID,
                   group_id: Optional[str]) -> dto.AccountGroup:
    if group_id is None or not str(group_id).strip():
        return _require_group(groups, company_id, coa.GRP_INDIRECT_EXPENSES)
    try:
        gid = uuid.UUID(str(group_id))
    except ValueError as exc:
        raise LedgerInputError("account_group_id must be a UUID") from exc
    g = groups.get(gid)
    if g is None or g.company_id != company_id:      # RLS-hidden → 404
        raise GroupNotFound("account_group_id is not a group of this company")
    if g.nature != coa.NATURE_EXPENSE:
        raise LedgerInputError(
            f"account_group_id must be an expense group ({g.name!r} is "
            f"{g.nature})")
    # Plan 0010 K11: Purchase Accounts (and its sub-groups) hold trading
    # nominals (kind=purchase), not payable expenses.
    if coa.GRP_PURCHASE in group_lineage(g, groups.get):
        raise LedgerInputError(
            f"account_group_id must be an expense group other than "
            f"{coa.GRP_PURCHASE!r} ({g.name!r} holds purchase ledgers)")
    return g


def create_ledger(body: NewLedger, *, org_id: uuid.UUID,
                  company_id: uuid.UUID, actor_user_id: Optional[uuid.UUID],
                  groups: AccountGroupRepo, ledgers: LedgerRepo,
                  parties: PartyRepo, audit_repo: AuditLogRepo,
                  audit: bool = True) -> dto.Ledger:
    """Create one ledger per contract C3 and audit it (``ledger.create``;
    ``audit=False`` when the caller writes its own row — M5). Returns the
    ledger."""
    kind = (body.kind or "").strip()
    if kind not in CREATABLE_KINDS:
        raise LedgerInputError(
            f"kind must be one of {', '.join(CREATABLE_KINDS)}")
    name = _clean_name(body.name)
    folded = name.casefold()
    if any(x.name.strip().casefold() == folded
           for x in ledgers.list_for_company(company_id)):
        raise LedgerNameTaken(f"a ledger named {name!r} already exists")

    party: Optional[dto.Party] = None
    if kind == "bank":
        group = _require_group(groups, company_id, coa.GRP_BANK_ACCOUNTS)
    elif kind == "expense":
        group = _expense_group(groups, company_id, body.account_group_id)
    else:
        gstin, state_code = _party_identity(body.gstin, body.state_code)
        control_code = (coa.CODE_SUNDRY_DEBTORS if kind == "customer"
                        else coa.CODE_SUNDRY_CREDITORS)
        control = ledgers.find_by_code(company_id, control_code)
        if control is None:
            raise LookupError(
                f"control ledger {control_code} is not seeded for this company")
        group = groups.get(control.account_group_id)
        extras = _party_extras(body, gstin)
        if body.reverse_charge_default is not None and \
                not isinstance(body.reverse_charge_default, bool):
            raise LedgerInputError(
                "reverse_charge_default must be true or false")
        extras["reverse_charge_default"] = (
            kind == "supplier" and bool(body.reverse_charge_default))
        holder = parties.find_by_gstin(company_id, gstin) if gstin else None
        if holder is not None:
            raise PartyGstinTaken(gstin_taken_message(gstin, holder.name))
        try:
            party = parties.create(
                org_id=org_id, company_id=company_id, name=name,
                party_type=kind, gstin=gstin, state_code=state_code, **extras)
        except DuplicatePartyName as exc:
            raise LedgerNameTaken(
                f"a party named {name!r} already exists") from exc
        except DuplicatePartyGstin as exc:
            raise PartyGstinTaken(str(exc)) from exc

    try:
        led = ledgers.create(
            org_id=org_id, company_id=company_id, account_group_id=group.id,
            name=name, is_system=False,
            party_id=party.id if party is not None else None)
    except DuplicateLedgerName as exc:
        raise LedgerNameTaken(f"a ledger named {name!r} already exists") from exc

    if not audit:
        return led
    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_LEDGER, entity_id=led.id,
        action=ACTION_LEDGER_CREATE,
        after={"id": str(led.id), "name": led.name, "kind": kind,
               "account_group_id": str(led.account_group_id),
               "party_id": str(party.id) if party is not None else None})
    return led
