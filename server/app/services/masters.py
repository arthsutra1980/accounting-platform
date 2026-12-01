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
from app.ports.ledger_repo import LedgerRepo, LedgerUsage
from app.ports.party_repo import PartyRepo
from app.services import ledger_balances as lb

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
