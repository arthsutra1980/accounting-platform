"""Masters: chart of accounts + parties (plan 0011, ADR-0029).

Reads (M1 chart of accounts, M2 parties) — every balance, position and
``can_*`` flag is computed here (P4); the client only formats. Writes (M3/M4/M8
ledgers, M5/M6/M9 parties) follow below.

ORM-free (P3): orchestrates the repository ports inside the request's
RLS-scoped transaction. Errors are typed so the route maps them to HTTP.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Dict, List, Optional

from app.domain import coa, ledger_kind
from app.domain import party_fields as pf
from app.domain.money import ZERO, quantize_money
from app.ports import dto
from app.ports.account_group_repo import AccountGroupRepo
from app.ports.ledger_entry_repo import LedgerEntryRepo
from app.ports.ledger_repo import (DuplicateLedgerName, LedgerInUse,
                                   LedgerRepo, LedgerUsage)
from app.ports.party_repo import (DuplicatePartyGstin, DuplicatePartyName,
                                  PartyRepo)
from app.services import ledger_balances as lb
from app.services import ledgers as ledger_service

NATURE_ORDER = (coa.NATURE_ASSET, coa.NATURE_LIABILITY, coa.NATURE_EQUITY,
                coa.NATURE_INCOME, coa.NATURE_EXPENSE)

POSITIONS = ("owes_us", "advance_received", "we_owe", "advance_paid",
             "settled")
SIDE_CUSTOMER = "customer"
SIDE_SUPPLIER = "supplier"

_UNUSED = LedgerUsage(has_entries=False, has_lines=False)


# --- pure rules ------------------------------------------------------------------
def ledger_flags(ledger: dto.Ledger, usage: LedgerUsage) -> dict:
    """M1 ``can_rename`` / ``can_move`` / ``can_delete``."""
    is_party = ledger.party_id is not None
    can_rename = (not ledger.is_system and not is_party
                  and not coa.is_inbox_nominal(ledger.name))
    return {
        "can_rename": can_rename,
        "can_move": can_rename and not usage.has_entries,
        "can_delete": (not ledger.is_system and not is_party
                       and not usage.has_entries and not usage.has_lines),
    }


def position(side: str, net: Decimal) -> str:
    """Where a party stands (Dr positive): customer Dr → owes_us, Cr →
    advance_received; supplier Cr → we_owe, Dr → advance_paid; 0 → settled."""
    if net == ZERO:
        return "settled"
    if side == SIDE_CUSTOMER:
        return "owes_us" if net > ZERO else "advance_received"
    return "we_owe" if net < ZERO else "advance_paid"


def _blank_none(value: Optional[str]) -> Optional[str]:
    return value if value else None


def _sort_key(text: str) -> tuple:
    return (text.casefold(), text)


# --- placement ----------------------------------------------------------------------
class _ControlGroups:
    """The groups of the SUNDRY_DEBTORS / SUNDRY_CREDITORS control ledgers: a
    party ledger in the first is a customer, in the second a supplier."""

    def __init__(self, ledgers: LedgerRepo, company_id: uuid.UUID):
        deb = ledgers.find_by_code(company_id, coa.CODE_SUNDRY_DEBTORS)
        cred = ledgers.find_by_code(company_id, coa.CODE_SUNDRY_CREDITORS)
        self.debtors = deb.account_group_id if deb else None
        self.creditors = cred.account_group_id if cred else None

    def side(self, ledger: dto.Ledger, party: dto.Party) -> str:
        if ledger.account_group_id == self.debtors:
            return SIDE_CUSTOMER
        if ledger.account_group_id == self.creditors:
            return SIDE_SUPPLIER
        # A party ledger outside both control groups cannot be made through
        # the app (party ledgers never move); fall back to its party type.
        return SIDE_SUPPLIER if party.party_type == SIDE_SUPPLIER else SIDE_CUSTOMER


def party_row(party: dto.Party, ledger: dto.Ledger, *, side: str,
              closing_net: Decimal, usage: LedgerUsage) -> dict:
    """The M2 row (also the M5/M6 response)."""
    net = quantize_money(closing_net)
    return {
        "party_id": str(party.id), "ledger_id": str(ledger.id),
        "name": party.name, "gstin": _blank_none(party.gstin),
        "state_code": party.state_code or "",
        "state_name": pf.state_name(party.state_code),
        "pan": _blank_none(party.pan), "address": _blank_none(party.address),
        "pincode": _blank_none(party.pincode),
        "registration_type": party.registration_type,
        "reverse_charge_default": bool(party.reverse_charge_default),
        "closing_net": lb.fmt_net(net), "position": position(side, net),
        "can_delete": not usage.has_entries and not usage.has_lines,
    }


# --- M1 -------------------------------------------------------------------------------
def chart_of_accounts(*, company_id: uuid.UUID, fy: dto.FinancialYear,
                      ledgers: LedgerRepo, groups: AccountGroupRepo,
                      parties: PartyRepo, entries: LedgerEntryRepo) -> dict:
    rows = ledgers.list_for_company(company_id)
    group_map = ledger_kind.by_id(groups.list_for_company(company_id))
    party_map = ledger_kind.by_id(parties.list_for_company(company_id))
    figs = lb.figures(entries, fy.id)
    use = lb.usage(ledgers, company_id)
    nature_rank = {n: i for i, n in enumerate(NATURE_ORDER)}

    out: List[dict] = []
    totals = {"opening_debit": ZERO, "opening_credit": ZERO,
              "closing_debit": ZERO, "closing_credit": ZERO}
    for led in rows:
        facts = ledger_kind.ledger_facts(led, group_map, party_map)
        f = figs.get(led.id, lb.LedgerFigures())
        for key, net in (("opening", f.opening_net), ("closing", f.closing_net)):
            if net > ZERO:
                totals[f"{key}_debit"] += net
            elif net < ZERO:
                totals[f"{key}_credit"] += -net
        out.append({
            "id": str(led.id), "name": led.name, "code": led.code,
            "is_system": led.is_system,
            "account_group_id": str(led.account_group_id),
            "group_name": facts["group_name"], "nature": facts["nature"],
            "kind": facts["kind"],
            "party_id": str(led.party_id) if led.party_id else None,
            "opening_net": lb.fmt_net(f.opening_net),
            "closing_net": lb.fmt_net(f.closing_net),
            **ledger_flags(led, use.get(led.id, _UNUSED)),
        })
    out.sort(key=lambda r: (nature_rank.get(r["nature"], len(nature_rank)),
                            _sort_key(r["group_name"]), _sort_key(r["name"])))
    return {"fy_id": str(fy.id), "fy_label": fy.label, "ledgers": out,
            "totals": {k: str(quantize_money(v)) for k, v in totals.items()}}


# --- M2 -------------------------------------------------------------------------------
def party_lists(*, company_id: uuid.UUID, fy: dto.FinancialYear,
                ledgers: LedgerRepo, parties: PartyRepo,
                entries: LedgerEntryRepo) -> dict:
    party_map = ledger_kind.by_id(parties.list_for_company(company_id))
    party_ledgers = [x for x in ledgers.list_for_company(company_id)
                     if x.party_id is not None and x.party_id in party_map]
    ids = [x.id for x in party_ledgers]
    figs = lb.figures(entries, fy.id, ledger_ids=ids) if ids else {}
    use = lb.usage(ledgers, company_id, ledger_ids=ids) if ids else {}
    control = _ControlGroups(ledgers, company_id)

    lists: Dict[str, List[dict]] = {SIDE_CUSTOMER: [], SIDE_SUPPLIER: []}
    for led in party_ledgers:
        party = party_map[led.party_id]
        side = control.side(led, party)
        lists[side].append(party_row(
            party, led, side=side,
            closing_net=figs.get(led.id, lb.LedgerFigures()).closing_net,
            usage=use.get(led.id, _UNUSED)))
    for rows in lists.values():
        rows.sort(key=lambda r: _sort_key(r["name"]))
    return {"fy_id": str(fy.id), "customers": lists[SIDE_CUSTOMER],
            "suppliers": lists[SIDE_SUPPLIER]}


# =====================================================================================
# Writes
# =====================================================================================
ENTITY_LEDGER = "ledger"
ENTITY_PARTY = "party"
ACTION_LEDGER_CREATE = "ledger.create"
ACTION_LEDGER_UPDATE = "ledger.update"
ACTION_LEDGER_DELETE = "ledger.delete"

MSG_SYSTEM = "System ledgers can't be changed"
MSG_PARTY_LEDGER_EDIT = "Edit this party from Parties"
MSG_PARTY_LEDGER_DELETE = "Delete this party from Parties"
MSG_NOMINAL = ("This ledger is used by the inbox to book invoices and can't be "
               "renamed or moved")
MSG_MOVE_USED = "This ledger has postings, so it can't move to another group"
MSG_LEDGER_IN_USE = "This ledger is in use, so it can't be deleted"
MSG_PARTIES_ONLY = ("Sundry Debtors and Sundry Creditors hold parties only. "
                    "Add a customer or supplier from Parties.")
# Party-only groups (ADR-0036): no plain ledger is created in or moved into them.
PARTY_ONLY_GROUPS = frozenset(
    (coa.GRP_SUNDRY_DEBTORS, coa.GRP_SUNDRY_CREDITORS))


class MastersInputError(ValueError):
    """Malformed masters input (→ 422)."""


class MastersConflict(ValueError):
    """A refused masters change (→ 409)."""


class MastersNotFound(LookupError):
    """An id that is not one of this company's (→ 404)."""


def _ledger_taken(name: str) -> MastersConflict:
    return MastersConflict(f"a ledger named '{name}' already exists")


def _reserved(name: str) -> MastersConflict:
    return MastersConflict(
        f"'{name}' is reserved for invoices booked from the inbox")


def parse_body(body, allowed: tuple, *, required: tuple = ()) -> Dict[str, str]:
    """A JSON object of string fields: unknown keys and non-string values →
    422 (``null`` reads as an empty string)."""
    if not isinstance(body, dict):
        raise MastersInputError("body must be a JSON object")
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise MastersInputError(
            f"unknown field(s): {', '.join(unknown)}; allowed fields are "
            f"{', '.join(allowed)}")
    out: Dict[str, str] = {}
    for key, value in body.items():
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise MastersInputError(f"{key} must be a string")
        out[key] = value
    for key in required:
        if not out.get(key, "").strip():
            raise MastersInputError(f"{key} is required")
    return out


def _clean_name(raw: str) -> str:
    try:
        return pf.clean_name(raw)
    except pf.FieldError as exc:
        raise MastersInputError(str(exc)) from exc


def _company_group(groups: AccountGroupRepo, company_id: uuid.UUID,
                   raw: str) -> dto.AccountGroup:
    try:
        gid = uuid.UUID(raw.strip())
    except ValueError as exc:
        raise MastersInputError("account_group_id must be a UUID") from exc
    g = groups.get(gid)
    if g is None or g.company_id != company_id:          # RLS-hidden → None
        raise MastersNotFound("Account group not found")
    return g


def _takes_plain_ledgers(group: dto.AccountGroup) -> None:
    if group.name in PARTY_ONLY_GROUPS:
        raise MastersConflict(MSG_PARTIES_ONLY)


def company_ledger(ledgers: LedgerRepo, company_id: uuid.UUID,
                   ledger_id: uuid.UUID) -> dto.Ledger:
    led = ledgers.get(ledger_id)
    if led is None or led.company_id != company_id:
        raise MastersNotFound("Ledger not found")
    return led


def _name_free(ledgers: LedgerRepo, parties: PartyRepo,
               company_id: uuid.UUID, name: str, *,
               ledger_id: Optional[uuid.UUID] = None,
               party_id: Optional[uuid.UUID] = None) -> None:
    """409 when another ledger or party already holds ``name`` (any case)."""
    led = ledgers.find_by_name(company_id, name)
    if led is not None and led.id != ledger_id:
        # Name the holder as stored, and say "party" when it is one.
        if led.party_id is not None:
            raise MastersConflict(f"a party named '{led.name}' already exists")
        raise _ledger_taken(led.name)
    par = parties.find_by_name(company_id, name)
    if par is not None and par.id != party_id:
        raise MastersConflict(f"a party named '{par.name}' already exists")


def ledger_out(led: dto.Ledger, groups: AccountGroupRepo,
               parties: PartyRepo, company_id: uuid.UUID
               ) -> tuple[dto.Ledger, dict]:
    """The ledger and its C1 facts (``group_name`` / ``nature`` / ``kind``);
    the route serialises them with ``ledger_dict``."""
    group_map = ledger_kind.by_id(groups.list_for_company(company_id))
    party = parties.get(led.party_id) if led.party_id else None
    return led, ledger_kind.ledger_facts(
        led, group_map, {party.id: party} if party else {})


# --- M3 --------------------------------------------------------------------------------
def create_ledger(body, *, org_id: uuid.UUID, company_id: uuid.UUID,
                  actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                  groups: AccountGroupRepo, parties: PartyRepo,
                  audit_repo) -> tuple[dto.Ledger, dict]:
    """M3: a plain ledger under any group of the company. Returns
    ``(ledger, facts)``."""
    fields = parse_body(body, ("name", "account_group_id"),
                        required=("account_group_id",))
    name = _clean_name(fields.get("name", ""))
    group = _company_group(groups, company_id, fields["account_group_id"])
    _takes_plain_ledgers(group)
    if coa.is_inbox_nominal(name):
        raise _reserved(name)
    _name_free(ledgers, parties, company_id, name)
    try:
        led = ledgers.create(org_id=org_id, company_id=company_id,
                             account_group_id=group.id, name=name,
                             is_system=False)
    except DuplicateLedgerName as exc:
        raise _ledger_taken(name) from exc
    out = ledger_out(led, groups, parties, company_id)
    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_LEDGER, entity_id=led.id,
        action=ACTION_LEDGER_CREATE,
        after={"id": str(led.id), "name": led.name, "kind": out[1]["kind"],
               "account_group_id": str(led.account_group_id),
               "party_id": None, "source": "masters"})
    return out


# --- M4 --------------------------------------------------------------------------------
def update_ledger(ledger_id: uuid.UUID, body, *, company_id: uuid.UUID,
                  actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                  groups: AccountGroupRepo, parties: PartyRepo,
                  audit_repo) -> tuple[dto.Ledger, dict]:
    """M4: rename and/or move (only while unused). Returns
    ``(ledger, facts)``."""
    led = company_ledger(ledgers, company_id, ledger_id)
    fields = parse_body(body, ("name", "account_group_id"))
    if led.is_system:
        raise MastersConflict(MSG_SYSTEM)
    if led.party_id is not None:
        raise MastersConflict(MSG_PARTY_LEDGER_EDIT)
    if coa.is_inbox_nominal(led.name):
        raise MastersConflict(MSG_NOMINAL)

    changes: dict = {}
    if "name" in fields and fields["name"].strip() != led.name:
        name = _clean_name(fields["name"])
        if coa.is_inbox_nominal(name):
            raise _reserved(name)
        _name_free(ledgers, parties, company_id, name, ledger_id=led.id)
        changes["name"] = name
    if "account_group_id" in fields:
        group = _company_group(groups, company_id, fields["account_group_id"])
        if group.id != led.account_group_id:
            _takes_plain_ledgers(group)
            changes["account_group_id"] = group.id
    if not changes:
        return ledger_out(led, groups, parties, company_id)

    ledgers.lock(led.id)
    if ("account_group_id" in changes
            and lb.usage(ledgers, company_id, ledger_ids=[led.id])
            .get(led.id, _UNUSED).has_entries):
        raise MastersConflict(MSG_MOVE_USED)
    try:
        updated = ledgers.update(led.id, **changes)
    except DuplicateLedgerName as exc:
        raise _ledger_taken(changes["name"]) from exc
    before = {k: str(getattr(led, k)) for k in changes}
    after = {k: str(getattr(updated, k)) for k in changes}
    audit_repo.record(
        org_id=led.org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_LEDGER, entity_id=led.id,
        action=ACTION_LEDGER_UPDATE, before=before, after=after)
    return ledger_out(updated, groups, parties, company_id)


# --- M8 --------------------------------------------------------------------------------
def delete_ledger(ledger_id: uuid.UUID, *, company_id: uuid.UUID,
                  actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                  audit_repo) -> None:
    """M8: delete a ledger nothing has ever referenced."""
    led = company_ledger(ledgers, company_id, ledger_id)
    if led.is_system:
        raise MastersConflict(MSG_SYSTEM)
    if led.party_id is not None:
        raise MastersConflict(MSG_PARTY_LEDGER_DELETE)
    ledgers.lock(led.id)
    use = lb.usage(ledgers, company_id, ledger_ids=[led.id]).get(led.id, _UNUSED)
    if use.has_entries or use.has_lines:
        raise MastersConflict(MSG_LEDGER_IN_USE)
    try:
        ledgers.delete(led.id)
    except LedgerInUse as exc:            # a reference landed meanwhile
        raise MastersConflict(MSG_LEDGER_IN_USE) from exc
    audit_repo.record(
        org_id=led.org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_LEDGER, entity_id=led.id,
        action=ACTION_LEDGER_DELETE,
        before={"id": str(led.id), "name": led.name, "code": led.code,
                "account_group_id": str(led.account_group_id),
                "party_id": None})


# =====================================================================================
# Parties (M5 / M6 / M9)
# =====================================================================================
ACTION_PARTY_CREATE = "party.create"
ACTION_PARTY_UPDATE = "party.update"
ACTION_PARTY_DELETE = "party.delete"

PARTY_TYPES = (SIDE_CUSTOMER, SIDE_SUPPLIER)
PARTY_FIELDS = ("name", "gstin", "state_code", "pan", "address", "pincode",
                "registration_type")
MSG_PARTY_IN_USE = "This party is in use, so it can't be deleted"


def _snapshot(p: dto.Party, ledger: Optional[dto.Ledger]) -> dict:
    out = {k: getattr(p, k) for k in PARTY_FIELDS}
    out["party_type"] = p.party_type
    out["reverse_charge_default"] = bool(p.reverse_charge_default)
    out["ledger_id"] = str(ledger.id) if ledger else None
    return out


def company_party(parties: PartyRepo, company_id: uuid.UUID,
                  party_id: uuid.UUID) -> dto.Party:
    p = parties.get(party_id)
    if p is None or p.company_id != company_id:
        raise MastersNotFound("Party not found")
    return p


def _row_for(party: dto.Party, ledger: dto.Ledger, *, ledgers: LedgerRepo,
             entries: LedgerEntryRepo, fy: Optional[dto.FinancialYear],
             company_id: uuid.UUID) -> dict:
    """One M2 row for ``party`` (closing balance in ``fy``; 0 without one)."""
    figs = (lb.figures(entries, fy.id, ledger_ids=[ledger.id])
            if fy is not None else {})
    use = lb.usage(ledgers, company_id, ledger_ids=[ledger.id])
    side = _ControlGroups(ledgers, company_id).side(ledger, party)
    return party_row(party, ledger, side=side,
                     closing_net=figs.get(ledger.id, lb.LedgerFigures()).closing_net,
                     usage=use.get(ledger.id, _UNUSED))


def _gstin_holder_conflict(parties: PartyRepo, company_id: uuid.UUID,
                           gstin: str, party_id: Optional[uuid.UUID] = None):
    holder = parties.find_by_gstin(company_id, gstin)
    if holder is not None and holder.id != party_id:
        raise MastersConflict(
            ledger_service.gstin_taken_message(gstin, holder.name))


def _pop_rcm_default(body):
    """Split ``reverse_charge_default`` (a bool, plan 0018 E-C4) off a party
    body, whose other fields are strings: (rest, value or None)."""
    if not isinstance(body, dict) or "reverse_charge_default" not in body:
        return body, None
    rest = dict(body)
    value = rest.pop("reverse_charge_default")
    if value is None:
        return rest, None
    if not isinstance(value, bool):
        raise MastersInputError("reverse_charge_default must be true or false")
    return rest, value


# --- M5 --------------------------------------------------------------------------------
def create_party(body, *, org_id: uuid.UUID, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                 groups: AccountGroupRepo, parties: PartyRepo,
                 entries: LedgerEntryRepo, audit_repo,
                 fy: Optional[dto.FinancialYear]) -> dict:
    """M5: a customer/supplier party + its ledger (via the C3 service).
    Returns the M2 row. Audited once as ``party.create``."""
    body, rcm_default = _pop_rcm_default(body)
    fields = parse_body(body, ("party_type",) + PARTY_FIELDS)
    party_type = fields.get("party_type", "").strip()
    if party_type not in PARTY_TYPES:
        raise MastersInputError(
            f"party_type must be one of {', '.join(PARTY_TYPES)}")
    name = _clean_name(fields.get("name", ""))
    gstin = pf.normalise_gstin(fields.get("gstin"))
    state = fields.get("state_code", "").strip()
    try:
        if gstin:
            pf.check_gstin(gstin)
            if state and state != pf.gstin_state(gstin):
                raise pf.gstin_state_conflict(state, gstin)
    except pf.FieldError as exc:
        raise MastersInputError(str(exc)) from exc
    if coa.is_inbox_nominal(name):
        raise _reserved(name)
    _name_free(ledgers, parties, company_id, name)
    if gstin:
        _gstin_holder_conflict(parties, company_id, gstin)

    try:
        led = ledger_service.create_ledger(
            ledger_service.NewLedger(
                kind=party_type, name=name, gstin=gstin, state_code=state,
                pan=fields.get("pan"), address=fields.get("address"),
                pincode=fields.get("pincode"),
                registration_type=fields.get("registration_type"),
                reverse_charge_default=(bool(rcm_default)
                                        if party_type == SIDE_SUPPLIER
                                        else False)),
            org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
            groups=groups, ledgers=ledgers, parties=parties,
            audit_repo=audit_repo, audit=False)
    except ledger_service.LedgerInputError as exc:
        raise MastersInputError(str(exc)) from exc
    except ledger_service.LedgerNameTaken as exc:
        raise MastersConflict(str(exc)) from exc
    party = parties.get(led.party_id)
    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
        entity_type=ENTITY_PARTY, entity_id=party.id,
        action=ACTION_PARTY_CREATE, after=_snapshot(party, led))
    return _row_for(party, led, ledgers=ledgers, entries=entries, fy=fy,
                    company_id=company_id)


# --- M6 --------------------------------------------------------------------------------
def _norm(value: Optional[str]) -> Optional[str]:
    return value if value else None


def _identity_changes(party: dto.Party, fields: Dict[str, str]) -> dict:
    """GSTIN / state / registration, checked together only when any of the
    three is in the patch."""
    out: dict = {}
    gstin = (pf.normalise_gstin(fields["gstin"]) if "gstin" in fields
             else pf.normalise_gstin(party.gstin))
    if "gstin" in fields:
        if gstin:
            pf.check_gstin(gstin)
        out["gstin"] = gstin or None
    if gstin:
        patched = fields.get("state_code", "").strip()
        if patched and patched != pf.gstin_state(gstin):
            raise pf.gstin_state_conflict(patched, gstin)
        out["state_code"] = pf.gstin_state(gstin)
    else:
        patched = fields.get("state_code", "").strip()
        out["state_code"] = pf.check_state_code(patched or party.state_code or "")
    if "registration_type" in fields and fields["registration_type"].strip():
        out["registration_type"] = pf.party_registration(
            gstin, fields["registration_type"])
    else:
        try:
            out["registration_type"] = pf.party_registration(
                gstin, party.registration_type)
        except pf.FieldError:             # e.g. GSTIN cleared on a Regular
            out["registration_type"] = pf.party_registration(gstin, None)
    return out


def update_party(party_id: uuid.UUID, body, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                 parties: PartyRepo, entries: LedgerEntryRepo, audit_repo,
                 fy: Optional[dto.FinancialYear]) -> dict:
    """M6: edit a party; a rename renames its ledger in the same
    transaction. Validates only what the patch touches. Returns the M2 row."""
    party = company_party(parties, company_id, party_id)
    if isinstance(body, dict) and "party_type" in body:
        raise MastersInputError("party_type can't be changed")
    body, rcm_default = _pop_rcm_default(body)
    fields = parse_body(body, PARTY_FIELDS)
    ledger = ledgers.find_by_party(party.id)
    if ledger is None:                # not listed by M2, so not editable here
        raise MastersNotFound("Party not found")

    wanted: dict = {}
    try:
        if "name" in fields and fields["name"].strip() != party.name:
            wanted["name"] = pf.clean_name(fields["name"])
        if {"gstin", "state_code", "registration_type"} & set(fields):
            wanted.update(_identity_changes(party, fields))
        if "pan" in fields:
            wanted["pan"] = pf.clean_pan(fields["pan"]) or None
        if "pincode" in fields:
            wanted["pincode"] = pf.clean_pincode(fields["pincode"]) or None
        if "address" in fields:
            wanted["address"] = fields["address"].strip() or None
        if rcm_default is not None and party.party_type == SIDE_SUPPLIER:
            wanted["reverse_charge_default"] = rcm_default
    except pf.FieldError as exc:
        raise MastersInputError(str(exc)) from exc

    changes = {k: v for k, v in wanted.items()
               if _norm(getattr(party, k)) != _norm(v)}
    if not changes:
        return _row_for(party, ledger, ledgers=ledgers, entries=entries,
                        fy=fy, company_id=company_id)

    if "name" in changes:
        name = changes["name"]
        if coa.is_inbox_nominal(name):
            raise _reserved(name)
        _name_free(ledgers, parties, company_id, name, ledger_id=ledger.id,
                   party_id=party.id)
    if changes.get("gstin"):
        _gstin_holder_conflict(parties, company_id, changes["gstin"], party.id)

    # lock order: ledger, then party (ADR-0029)
    ledgers.lock(ledger.id)
    parties.lock(party.id)
    try:
        updated = parties.update(party.id, changes)
        if "name" in changes:
            ledger = ledgers.update(ledger.id, name=changes["name"])
    except (DuplicatePartyName, DuplicateLedgerName) as exc:
        raise MastersConflict(
            f"a ledger named '{changes['name']}' already exists") from exc
    except DuplicatePartyGstin as exc:
        raise MastersConflict(ledger_service.gstin_taken_message(
            changes["gstin"], "another party")) from exc
    audit_repo.record(
        org_id=party.org_id, company_id=company_id,
        actor_user_id=actor_user_id, entity_type=ENTITY_PARTY,
        entity_id=party.id, action=ACTION_PARTY_UPDATE,
        before={k: getattr(party, k) for k in changes},
        after={k: getattr(updated, k) for k in changes})
    return _row_for(updated, ledger, ledgers=ledgers, entries=entries, fy=fy,
                    company_id=company_id)


# --- M9 --------------------------------------------------------------------------------
def delete_party(party_id: uuid.UUID, *, company_id: uuid.UUID,
                 actor_user_id: Optional[uuid.UUID], ledgers: LedgerRepo,
                 parties: PartyRepo, audit_repo) -> None:
    """M9: delete a party and its ledger while the ledger is unused."""
    party = company_party(parties, company_id, party_id)
    ledger = ledgers.find_by_party(party.id)
    if ledger is not None:
        ledgers.lock(ledger.id)
        use = lb.usage(ledgers, company_id, ledger_ids=[ledger.id]).get(
            ledger.id, _UNUSED)
        if use.has_entries or use.has_lines:
            raise MastersConflict(MSG_PARTY_IN_USE)
    parties.lock(party.id)
    before = _snapshot(party, ledger)
    try:
        if ledger is not None:
            ledgers.delete(ledger.id)
        parties.delete(party.id)
    except LedgerInUse as exc:
        raise MastersConflict(MSG_PARTY_IN_USE) from exc
    audit_repo.record(
        org_id=party.org_id, company_id=company_id,
        actor_user_id=actor_user_id, entity_type=ENTITY_PARTY,
        entity_id=party.id, action=ACTION_PARTY_DELETE, before=before)
