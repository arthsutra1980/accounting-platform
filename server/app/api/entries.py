"""Guided manual entry API (plan 0009 BE6, contract C4/C5, ADR-0027).

``POST /api/v1/entries/preview`` composes the balanced Dr/Cr lines + GST for an
EntryIntent and **writes nothing**; ``POST /api/v1/entries`` re-composes the
same lines, find-or-creates the per-rate nominal ledger if it does not exist
yet, and saves a **draft** voucher through ``vouchers.create_draft``
(``source="manual"``) — all in the request's one RLS-scoped transaction.
Posting stays on ``POST /vouchers/{id}/post`` (maker-checker unchanged).

The maths and the per-type rules live in the pure ``app.domain.manual_entry``
(P4 — the client only renders the preview); this module only resolves ids under
RLS (another company's fy / ledger reads as 404) and maps errors to HTTP.
Both routes need ``vouchers:write``.
"""
from __future__ import annotations

import uuid
from typing import Annotated, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import (get_account_group_repo, get_audit_log_repo,
                      get_company_repo, get_document_repo,
                      get_financial_year_repo, get_ledger_entry_repo,
                      get_ledger_repo, get_party_repo, get_stock_repo,
                      get_voucher_repo, get_voucher_type_repo)
from app.domain import coa, gst_detail, ledger_kind, manual_entry
from app.domain import notes as note_rules
from app.domain.money import to_decimal
from app.ports.session_store import SessionData
from app.ports.stock_repo import ItemLineInput
from app.ports.voucher_repo import DraftLineInput, GstDetailInput
from app.services import authz, cash_controls, masters_seed, voucher_gst, vouchers
from app.services import notes as notes_service
from app.services import stock_valuation
from app.services.audit import ENTITY_VOUCHER, voucher_snapshot

from .schemas import EntryIntentIn
from .security import require_permission, tenant_context
from .serializers import voucher_dict

router = APIRouter(prefix="/api/v1", tags=["entries"])

WriteCtx = Annotated[SessionData, Depends(tenant_context)]

ACTION_ENTRY_CREATE = "entry.create"

_SLOT_FIELD = {"party": "party_ledger_id", "cash_bank": "cash_bank_ledger_id",
               "expense": "expense_ledger_id"}
_TAX_CODES = (coa.CODE_OUTPUT_CGST, coa.CODE_OUTPUT_SGST, coa.CODE_OUTPUT_IGST,
              coa.CODE_INPUT_CGST, coa.CODE_INPUT_SGST, coa.CODE_INPUT_IGST,
              coa.CODE_ROUND_OFF)


class _Repos:
    """The repository ports one entry request reads (all RLS-scoped)."""

    def __init__(self, fy_repo=Depends(get_financial_year_repo),
                 ledger_repo=Depends(get_ledger_repo),
                 group_repo=Depends(get_account_group_repo),
                 party_repo=Depends(get_party_repo),
                 voucher_type_repo=Depends(get_voucher_type_repo),
                 company_repo=Depends(get_company_repo),
                 stock_repo=Depends(get_stock_repo),
                 voucher_repo=Depends(get_voucher_repo)):
        self.vouchers = voucher_repo
        self.stock = stock_repo
        self.fy = fy_repo
        self.ledgers = ledger_repo
        self.groups = group_repo
        self.parties = party_repo
        self.voucher_types = voucher_type_repo
        self.companies = company_repo


def _fact(repos: _Repos, led) -> manual_entry.LedgerFact:
    group = repos.groups.get(led.account_group_id)
    party = repos.parties.get(led.party_id) if led.party_id else None
    return manual_entry.LedgerFact(
        id=led.id, name=led.name,
        kind=ledger_kind.ledger_kind(
            led, group, party,
            ledger_kind.group_lineage(group, repos.groups.get)),
        state_code=(party.state_code or "") if party else "",
        gstin=(party.gstin or "") if party else "",
        registration_type=(party.registration_type or "") if party else "",
        reverse_charge_default=bool(party.reverse_charge_default)
        if party else False,
        is_control=led.code in (coa.CODE_SUNDRY_DEBTORS,
                                coa.CODE_SUNDRY_CREDITORS))


def _parse(body: EntryIntentIn) -> manual_entry.EntryIntent:
    try:
        return manual_entry.parse_intent(body.model_dump())
    except manual_entry.EntryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


def _resolve(intent: manual_entry.EntryIntent, company_id: uuid.UUID,
             repos: _Repos) -> manual_entry.EntryFacts:
    """Look every referenced id up under RLS (absent / foreign → 404) and
    gather the facts the composer needs."""
    fy = repos.fy.get(intent.fy_id)
    if fy is None or fy.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "fy_id: financial year not found")
    slots: Dict[str, manual_entry.LedgerFact] = {}
    for slot, ledger_id in intent.ledger_slots().items():
        led = repos.ledgers.get(ledger_id)
        if led is None or led.company_id != company_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND,
                                f"{_SLOT_FIELD[slot]}: ledger not found")
        slots[slot] = _fact(repos, led)

    vt_code = manual_entry.VOUCHER_TYPE_CODE[intent.type]
    vt = repos.voucher_types.find_by_code(company_id, vt_code)
    if vt is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"voucher type {vt_code} is not set up for this "
                            f"company")
    company = repos.companies.get(company_id)
    original = _resolve_original(intent, company_id, repos)
    system: Dict[str, manual_entry.LedgerFact] = {}
    nominal: Optional[manual_entry.LedgerFact] = None
    nominal_name = ""
    item_facts: Dict[uuid.UUID, manual_entry.ItemFact] = {}
    nominals: Dict = {}
    nominal_names: Dict = {}
    system_names: Dict[str, str] = {}
    if intent.is_gst_doc:
        for code in _TAX_CODES:
            led = repos.ledgers.find_by_code(company_id, code)
            if led is not None:
                system[code] = manual_entry.LedgerFact(led.id, led.name, "tax")
        # E-C2: the on-demand RCM / cess heads this entry may use
        for code in _on_demand_codes(intent):
            led = repos.ledgers.find_by_code(company_id, code)
            if led is not None:
                system[code] = manual_entry.LedgerFact(led.id, led.name, "tax")
            else:
                system_names[code] = (masters_seed.system_ledger_name(
                    company_id, code, repos.ledgers)
                    or coa.ON_DEMAND_LEDGERS[code].name)
    if intent.has_items:
        found_items = repos.stock.get_items(
            {x.stock_item_id for x in intent.items})
        for i, x in enumerate(intent.items):
            it = found_items.get(x.stock_item_id)
            if it is None or it.company_id != company_id:
                raise HTTPException(status.HTTP_404_NOT_FOUND,
                                    f"items[{i}].stock_item_id: stock item "
                                    f"not found")
            item_facts[it.id] = manual_entry.ItemFact(
                id=it.id, name=it.name, unit=it.unit, gst_rate=it.gst_rate,
                hsn_sac=it.hsn_sac, cess_rate=it.cess_rate)
        facts0 = manual_entry.EntryFacts(
            fy_start=fy.start_date, fy_end=fy.end_date, fy_label=fy.label,
            company_state_code="", voucher_type_id=vt.id,
            voucher_type_name=vt.name, slots={}, item_facts=item_facts,
            original=original)
        for rate in {manual_entry.item_rate(x, facts0) for x in intent.items}:
            spec = manual_entry.nominal_spec_for(intent.type, rate)
            nominal_names[rate] = spec.name
            found = repos.ledgers.find_by_name(company_id, spec.name)
            nominals[rate] = (manual_entry.LedgerFact(found.id, found.name,
                                                      "nominal")
                              if found is not None else None)
    elif intent.is_gst_doc:
        spec = intent.nominal_spec()
        nominal_name = spec.name
        found = repos.ledgers.find_by_name(company_id, spec.name)
        if found is not None:
            nominal = manual_entry.LedgerFact(found.id, found.name, "nominal")
    return manual_entry.EntryFacts(
        fy_start=fy.start_date, fy_end=fy.end_date, fy_label=fy.label,
        company_state_code=(company.state_code or "") if company else "",
        voucher_type_id=vt.id, voucher_type_name=vt.name, slots=slots,
        system=system, nominal=nominal, nominal_name=nominal_name,
        item_facts=item_facts, nominals=nominals, nominal_names=nominal_names,
        original=original,
        stock_enabled=bool(company.stock_enabled) if company else True,
        system_names=system_names)


def _on_demand_codes(intent) -> tuple:
    """The on-demand system ledgers an entry of this type may post to: the
    RCM heads on the purchase side (purchase, debit note); the cess heads of
    its side."""
    if intent.direction == "purchase":
        return tuple(c for c in coa.ON_DEMAND_LEDGERS
                     if c.startswith("INPUT_") or c.endswith("_RCM"))
    return (coa.CODE_OUTPUT_CESS,)


def _resolve_original(intent, company_id: uuid.UUID, repos: _Repos
                      ) -> Optional[note_rules.OriginalFacts]:
    """The invoice a credit/debit note is against (B-C3): 404 when it is not in
    this company, 409 when it is the wrong type / party / not posted+live."""
    if not intent.is_note or intent.against_voucher_id is None:
        return None
    try:
        return notes_service.resolve_original(
            intent.type, intent.against_voucher_id, company_id=company_id,
            party_ledger=intent.party_ledger_id,
            ports=notes_service.NotePorts(
                voucher_repo=repos.vouchers, ledger_repo=repos.ledgers,
                company_repo=repos.companies))
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "against_voucher_id: voucher not found") from exc
    except note_rules.NoteRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


def _note_limit(intent, facts, preview) -> Optional[str]:
    """B-C4 on a composed note: the first limit it would break, else None."""
    if facts.original is None:
        return None
    lines = [gst_detail.line_from_dict(x) for x in preview["gst"]["lines"]]
    items = [(uuid.UUID(x["stock_item_id"]), to_decimal(x["qty"]))
             for x in preview["items"]]
    names = {uuid.UUID(x["stock_item_id"]): x["name"]
             for x in preview["items"]}
    return notes_service.check_limits(intent.type, facts.original, lines,
                                      items, names)


def _compose(intent, facts) -> dict:
    try:
        return manual_entry.compose(intent, facts)
    except manual_entry.EntryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except LookupError as exc:          # a system ledger is not seeded
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/entries/preview")
def preview_entry(body: EntryIntentIn, session: WriteCtx,
                  _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                  repos: _Repos = Depends(),
                  entry_repo=Depends(get_ledger_entry_repo),
                  voucher_repo=Depends(get_voucher_repo)):
    """The balanced lines + GST for an intent (contract C4), plus the projected
    cash/bank balances (plan 0010 K9 ``balance_checks``) and the GST detail +
    ``gst_warnings`` (plan 0018 A-C1). Writes nothing."""
    intent = _parse(body)
    facts = _resolve(intent, session.active_company_id, repos)
    preview = _compose(intent, facts)
    _duplicate_warning(intent, facts, preview, session.active_company_id,
                       voucher_repo)
    fy = repos.fy.get(intent.fy_id)
    preview["balance_checks"] = cash_controls.balance_checks(
        [(uuid.UUID(x["ledger_id"]), to_decimal(x["debit"]),
          to_decimal(x["credit"]))
         for x in preview["lines"] if x["ledger_id"] is not None],
        on=intent.date, fy=fy, ledgers=repos.ledgers, groups=repos.groups,
        entries=entry_repo)
    preview["stock_checks"] = _stock_checks(intent, facts, fy, repos)
    if intent.is_note and facts.original is not None:
        # The preview shows what is left; an over-limit note is flagged here
        # and refused (409) when it is saved or posted (B-C3/B-C4).
        preview["note_balance"] = notes_service.balance_of(facts.original)
        over = _note_limit(intent, facts, preview)
        if over:
            preview["gst_warnings"].append(over)
    return {"preview": preview}


class _DupPorts:
    """Just the voucher repo, for the duplicate-invoice lookup."""

    def __init__(self, voucher_repo):
        self.voucher_repo = voucher_repo


def _duplicate_warning(intent, facts, preview, company_id, voucher_repo) -> None:
    """A-C1: a purchase whose supplier invoice is already posted warns (the post
    itself is refused later)."""
    if intent.type != "purchase" or not intent.party_invoice_no:
        return
    party = facts.slots.get("party")
    if party is None or not party.gstin:
        return
    other = voucher_gst.duplicate_of(
        company_id=company_id, fy_id=intent.fy_id, gstin=party.gstin,
        invoice_no=intent.party_invoice_no, ports=_DupPorts(voucher_repo))
    if other is not None:
        preview["gst_warnings"].append(
            f"A posted purchase from this supplier already has invoice no. "
            f"{other.party_invoice_no} ({other.number})")


def _stock_checks(intent, facts, fy, repos: _Repos) -> list:
    """S5: one row per distinct item of a SALES entry — and of a debit note's
    purchase return — ([] otherwise)."""
    if intent.type not in ("sales", "debit_note") or not intent.has_items:
        return []
    return stock_valuation.stock_checks(
        repos.stock, fy, intent.date,
        [(facts.item_facts[x.stock_item_id], x.qty) for x in intent.items],
        action="sale" if intent.type == "sales" else "return")


@router.post("/entries", status_code=201)
def create_entry(body: EntryIntentIn, session: WriteCtx,
                 _perm=Depends(require_permission(authz.VOUCHERS_WRITE)),
                 repos: _Repos = Depends(),
                 voucher_repo=Depends(get_voucher_repo),
                 document_repo=Depends(get_document_repo),
                 audit_repo=Depends(get_audit_log_repo)):
    """Compose exactly as the preview, create the nominal ledger if needed, and
    save a draft voucher (contract C5). Audited as ``entry.create``."""
    org_id, company_id = session.active_org_id, session.active_company_id
    intent = _parse(body)
    facts = _resolve(intent, company_id, repos)
    preview = _compose(intent, facts)
    gst = None
    if intent.is_note:
        over = _note_limit(intent, facts, preview)
        if over is None and intent.type == "debit_note" and intent.has_items:
            over = stock_valuation.return_shortfall(
                repos.stock, repos.fy.get(intent.fy_id), intent.date,
                [(facts.item_facts[x.stock_item_id], x.qty)
                 for x in intent.items])
        if over:
            raise HTTPException(status.HTTP_409_CONFLICT, over)
    if intent.is_gst_doc:
        orig = facts.original
        gst = GstDetailInput(
            party_invoice_no=intent.party_invoice_no,
            party_invoice_date=intent.party_invoice_date,
            external_invoice_no=intent.external_invoice_no,
            place_of_supply=preview["gst"]["place_of_supply"],
            party_gstin=preview["gst"]["party_gstin"],
            gst_detail_status=manual_entry.gst_status(
                intent, facts.slots["party"], preview),
            lines=[gst_detail.line_from_dict(x)
                   for x in preview["gst"]["lines"]],
            against_voucher_id=intent.against_voucher_id,
            original_invoice_no=(orig.invoice_no if orig is not None
                                 else intent.original_invoice_no),
            original_invoice_date=(orig.invoice_date if orig is not None
                                   else intent.original_invoice_date),
            note_reason=intent.note_reason,
            reverse_charge=bool(preview["gst"].get("reverse_charge")))

    resolver = (masters_seed.resolve_sales_nominal
                if intent.direction == "sales"
                else masters_seed.resolve_purchase_nominal)
    rate_by_name = ({name: rate for rate, name in facts.nominal_names.items()}
                    if intent.has_items else
                    {facts.nominal_name: intent.gst_rate})
    created: Dict[str, str] = {}
    code_by_name = {name: code for code, name in facts.system_names.items()}
    for x in preview["lines"]:
        if (x["will_create"] and x["role"] == "tax"
                and x["ledger_name"] not in created):
            try:
                created[x["ledger_name"]] = str(
                    masters_seed.resolve_system_ledger(
                        org_id=org_id, company_id=company_id,
                        code=code_by_name[x["ledger_name"]],
                        groups=repos.groups, ledgers=repos.ledgers).id)
            except LookupError as exc:
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    str(exc)) from exc
        elif x["will_create"] and x["ledger_name"] not in created:
            rate = manual_entry._rate_for_name(rate_by_name[x["ledger_name"]])
            created[x["ledger_name"]] = str(resolver(
                org_id=org_id, company_id=company_id, rate=rate,
                groups=repos.groups, ledgers=repos.ledgers).id)
    lines = [DraftLineInput(
        ledger_id=uuid.UUID(x["ledger_id"] or created[x["ledger_name"]]),
        debit=to_decimal(x["debit"]), credit=to_decimal(x["credit"]))
        for x in preview["lines"]]
    items = [ItemLineInput(
        stock_item_id=uuid.UUID(x["stock_item_id"]),
        qty=to_decimal(x["qty"]), unit=x["unit"], rate=to_decimal(x["rate"]),
        value=to_decimal(x["taxable_value"]),
        gst_rate=to_decimal(x["gst_rate"]),
        cess_rate=to_decimal(x["cess_rate"])) for x in preview["items"]]
    try:
        v = vouchers.create_draft(
            voucher_repo, org_id=org_id, company_id=company_id,
            fy_id=intent.fy_id, voucher_type_id=facts.voucher_type_id,
            date=intent.date, lines=lines, ledger_repo=repos.ledgers,
            financial_year_repo=repos.fy,
            voucher_type_repo=repos.voucher_types, document_repo=document_repo,
            narration=intent.narration
            or manual_entry.default_narration(intent, preview),
            source="manual", created_by=session.user_id, items=items,
            stock_repo=repos.stock, gst=gst)
    except vouchers.CrossCompanyReference as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except vouchers.VoucherValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    audit_repo.record(
        org_id=org_id, company_id=company_id, actor_user_id=session.user_id,
        entity_type=ENTITY_VOUCHER, entity_id=v.id, action=ACTION_ENTRY_CREATE,
        after={**voucher_snapshot(v), "entry_type": intent.type})
    return {"voucher": voucher_dict(v)}
