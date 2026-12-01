"""Create a ledger from the New entry page (plan 0009 BE4, contract C3).

Four kinds, each with a fixed placement (ADR-0027):

  * ``bank``     → group ``Bank Accounts``
  * ``expense``  → the given ``account_group_id`` (must be an expense-nature
                   group of this company) or ``Indirect Expenses``
  * ``customer`` / ``supplier`` → a ``parties`` row (``party_type`` = kind) and
                   its ledger, with ``party_id`` set, under the same group as the
                   ``SUNDRY_DEBTORS`` / ``SUNDRY_CREDITORS`` control ledger —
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
from app.domain.config import STATE_CODES
from app.domain.ledger_kind import group_lineage
from app.domain.validate import validate_gstin
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.ledger_repo import DuplicateLedgerName, LedgerRepo
from app.ports.party_repo import (DuplicatePartyGstin, DuplicatePartyName,
                                  PartyRepo)

ENTITY_LEDGER = "ledger"
ACTION_LEDGER_CREATE = "ledger.create"

CREATABLE_KINDS = ("bank", "expense", "customer", "supplier")
MAX_NAME_LEN = 120


class LedgerInputError(ValueError):
    """Malformed create-ledger input (→ 422)."""


class LedgerNameTaken(ValueError):
    """A ledger with this name (case-insensitive, trimmed) exists (→ 409)."""


class GroupNotFound(LookupError):
    """``account_group_id`` is not a group of this company (→ 404)."""


@dataclass(frozen=True)
class NewLedger:
    kind: Optional[str]
    name: Optional[str]
    account_group_id: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None


def _clean_name(name: Optional[str]) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise LedgerInputError("name must not be blank")
    if len(cleaned) > MAX_NAME_LEN:
        raise LedgerInputError(
            f"name must be at most {MAX_NAME_LEN} characters")
    return cleaned


def _party_identity(gstin: Optional[str],
                    state_code: Optional[str]) -> tuple[Optional[str], str]:
    """(normalised gstin or None, state_code) for a customer/supplier."""
    raw = (gstin or "").strip()
    if raw:
        g = raw.upper().replace(" ", "")
        ok, reason = validate_gstin(g)
        if not ok:
            raise LedgerInputError(f"gstin: {reason}")
        return g, g[:2]
    sc = (state_code or "").strip()
    if not sc:
        raise LedgerInputError(
            "state_code is required for a party without a gstin")
    if len(sc) != 2 or not sc.isdigit() or sc not in STATE_CODES:
        raise LedgerInputError(
            f"state_code {sc!r} is not a valid 2-digit GST state code")
    return None, sc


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
                  parties: PartyRepo, audit_repo: AuditLogRepo) -> dto.Ledger:
    """Create one ledger per contract C3 and audit it. Returns the ledger."""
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
        try:
            party = parties.create(
                org_id=org_id, company_id=company_id, name=name,
                party_type=kind, gstin=gstin, state_code=state_code,
                registration_type="Regular" if gstin else "Unregistered")
        except DuplicatePartyName as exc:
            raise LedgerNameTaken(
                f"a party named {name!r} already exists") from exc
        except DuplicatePartyGstin as exc:
            raise LedgerNameTaken(str(exc)) from exc

    try:
        led = ledgers.create(
            org_id=org_id, company_id=company_id, account_group_id=group.id,
            name=name, is_system=False,
            party_id=party.id if party is not None else None)
    except DuplicateLedgerName as exc:
        raise LedgerNameTaken(f"a ledger named {name!r} already exists") from exc

    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_LEDGER, entity_id=led.id,
        action=ACTION_LEDGER_CREATE,
        after={"id": str(led.id), "name": led.name, "kind": kind,
               "account_group_id": str(led.account_group_id),
               "party_id": str(party.id) if party is not None else None})
    return led
