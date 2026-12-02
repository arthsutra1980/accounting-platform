"""Inbox stock items — mappings, line statuses, create-from-line (plan 0012b BE3).

Everything the document inbox needs from stock, ORM-free (P3):

  * ``load_context`` — one query each for the company flag, items, mappings and
    parties; the context then classifies any number of lines with no further
    I/O (the T2 list stays constant-query);
  * ``evaluate_invoice`` — the invoice's party (as the bridge would resolve it,
    read-only) and the status of each shown line (``app.domain.stock_match``);
  * T3 ``set_mapping`` / T4 ``delete_mapping`` / T5 ``mapping_rows`` /
    T6 ``create_item_from_line`` — the permission rules of "Who may do what":
    ``stock:write`` adds a mapping only for a line that currently needs an item;
    changing, deleting or overriding needs ``masters:write``.

Errors: ``StockInputError`` → 422, ``StockNotFound`` → 404, ``StockConflict``
→ 409, ``MappingForbidden`` → 403 (all mapped by the router).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

from app.domain import party_fields as pf
from app.domain import stock as sd
from app.domain import stock_match as sm
from app.domain.validate import validate_gstin
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.stock_mapping_repo import StockMappingRepo
from app.services import stock_items as si

StockInputError = sd.StockInputError
StockNotFound = si.StockNotFound
StockConflict = si.StockConflict

ENTITY_MAPPING = "stock_mapping"
ACTION_SET = "stock_mapping.set"
ACTION_DELETE = "stock_mapping.delete"

MAPPING_NOT_FOUND = "Stock mapping not found"
DOC_NOT_FOUND = "Document not found"
PARTY_NOT_FOUND = "Party not found"
FORBIDDEN_CHANGE = "Only an accountant can change an existing mapping"
STALE_READING = "The reading changed — refresh and try again"
NO_PARTY = "This invoice's party doesn't exist yet; map for all parties"
NO_DESCRIPTION_LINE = ("This line has no description; edit the reading "
                       "before creating an item")
NAME_TOO_LONG = "Give the item a shorter name"
NEEDS_RATE = "Choose a GST rate for this item"
MAX_LINES_LISTED = 100        # T2: lines evaluated per invoice
_ITEM_FIELDS = ("description", "hsn_sac", "quantity", "unit", "rate",
                "taxable_value", "gst_rate")


class MappingForbidden(PermissionError):
    """→ 403."""


# --- context ---------------------------------------------------------------------
@dataclass
class StockCtx:
    stock_enabled: bool
    index: sm.StockIndex
    by_gstin: Dict[str, dto.Party] = field(default_factory=dict)
    by_name: Dict[str, dto.Party] = field(default_factory=dict)
    parties: Dict[uuid.UUID, dto.Party] = field(default_factory=dict)

    def party_for(self, invoice: dict) -> Optional[dto.Party]:
        """The party the bridge would use: a valid GSTIN first, then the name
        (case-insensitive); None when the invoice names none or it does not
        exist yet."""
        gstin = pf.normalise_gstin(str(invoice.get("party_gstin") or ""))
        if gstin and validate_gstin(gstin)[0] and gstin in self.by_gstin:
            return self.by_gstin[gstin]
        name = invoice.get("party_name")
        if isinstance(name, str) and name:
            return self.by_name.get(name.lower())
        return None


def load_context(*, company_repo, stock_repo, mapping_repo: StockMappingRepo,
                 party_repo, company_id: uuid.UUID) -> StockCtx:
    company = company_repo.get(company_id)
    enabled = bool(company is not None and company.stock_enabled)
    items = [sm.ItemRef(i.id, i.name, i.unit)
             for i in stock_repo.list_items(company_id)]
    maps = [sm.MappingRef(x.id, x.description_key, x.stock_item_id, x.party_id)
            for x in mapping_repo.list_for_company(company_id)]
    parties = party_repo.list_for_company(company_id)
    ctx = StockCtx(enabled, sm.StockIndex.build(items, maps),
                   parties={p.id: p for p in parties})
    for p in parties:
        g = pf.normalise_gstin(str(p.gstin or ""))
        if g:
            ctx.by_gstin[g] = p
        ctx.by_name[p.name.lower()] = p
    return ctx


# --- statuses --------------------------------------------------------------------
def shown_items(invoice: dict) -> List[dict]:
    """The invoice's line dicts as the inbox shows them (indices into this list
    are the ``line_index`` of T6)."""
    items = invoice.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(
        items, list) else []


def line_object(item: dict) -> SimpleNamespace:
    return SimpleNamespace(**{f: item.get(f) for f in _ITEM_FIELDS})


def evaluate_invoice(invoice: dict, ctx: StockCtx, *, kind: str = "invoice",
                     limit: Optional[int] = None
                     ) -> "tuple[Optional[uuid.UUID], List[sm.LineStock]]":
    """(party id the bridge would use, status per shown line)."""
    enabled = ctx.stock_enabled and kind == "invoice"
    party = ctx.party_for(invoice) if kind == "invoice" else None
    pid = party.id if party is not None else None
    lines = shown_items(invoice)
    if limit is not None:
        lines = lines[:limit]
    return pid, [sm.classify_line(line_object(i), pid, ctx.index,
                                  stock_enabled=enabled) for i in lines]


def has_new_item(invoices: Sequence[dict], ctx: StockCtx, *,
                 kind: str) -> Optional[bool]:
    """T2 ``has_new_item``: None for non-invoice documents, no reading, or
    stock disabled; else whether any line needs an item."""
    if kind != "invoice" or not invoices or not ctx.stock_enabled:
        return None
    return any(ls.status == sm.NEEDS_ITEM
               for inv in invoices
               for ls in evaluate_invoice(inv, ctx, limit=MAX_LINES_LISTED)[1])


# --- mapping rows (T5) -------------------------------------------------------------
def _iso(ts) -> Optional[str]:
    return ts.isoformat() if ts else None


def _user_name(u: Optional[dto.User]) -> Optional[str]:
    return None if u is None else (u.name or u.email)


def mapping_rows(mappings: Sequence[dto.StockMapping], *, party_repo,
                 stock_repo, user_repo, company_id: uuid.UUID) -> List[dict]:
    """T5 rows, ordered as given; names resolved in three batched queries."""
    if not mappings:
        return []
    parties = {p.id: p for p in party_repo.list_for_company(company_id)}
    items = stock_repo.get_items([x.stock_item_id for x in mappings
                                  if x.stock_item_id])
    users = user_repo.get_many({u for x in mappings
                                for u in (x.created_by, x.updated_by) if u})
    out = []
    for x in mappings:
        party = parties.get(x.party_id) if x.party_id else None
        item = items.get(x.stock_item_id) if x.stock_item_id else None
        out.append({
            "id": str(x.id), "description_key": x.description_key,
            "party_id": str(x.party_id) if x.party_id else None,
            "party_name": party.name if party else None,
            "stock_item_id": str(x.stock_item_id) if x.stock_item_id else None,
            "stock_item_name": item.name if item else None,
            "updated_at": _iso(x.updated_at),
            "updated_by_name": _user_name(users.get(x.updated_by)),
            "created_by_name": _user_name(users.get(x.created_by)),
            "source_document_id": (str(x.source_document_id)
                                   if x.source_document_id else None)})
    return out


def list_mappings(*, mapping_repo, party_repo, stock_repo, user_repo,
                  company_id: uuid.UUID, stock_item_id: Any = None,
                  not_stock: bool = False, party_id: Any = None
                  ) -> List[dict]:
    """T5. A filter id of another company (or malformed) is 404."""
    item = (si.company_item(stock_repo, company_id, stock_item_id).id
            if stock_item_id else None)
    party = _company_party(party_repo, company_id, party_id) if party_id else None
    rows = mapping_repo.list_for_company(
        company_id, stock_item_id=item, not_stock=not_stock,
        party_id=party.id if party else None)
    rows = _order_rows(rows, party_repo, company_id)
    return mapping_rows(rows, party_repo=party_repo, stock_repo=stock_repo,
                        user_repo=user_repo, company_id=company_id)


def _order_rows(rows, party_repo, company_id):
    """key, then party name (company-wide first)."""
    names = {p.id: p.name.lower() for p in party_repo.list_for_company(company_id)}
    return sorted(rows, key=lambda x: (
        x.description_key, x.party_id is not None,
        names.get(x.party_id, ""), str(x.id)))


# --- guards -----------------------------------------------------------------------
def _uuid(raw: Any, not_found: str) -> uuid.UUID:
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError) as exc:
        raise StockNotFound(not_found) from exc


def _company_party(party_repo, company_id, party_id) -> dto.Party:
    p = party_repo.get(_uuid(party_id, PARTY_NOT_FOUND))
    if p is None or p.company_id != company_id:
        raise StockNotFound(PARTY_NOT_FOUND)
    return p


def _company_document(document_repo, company_id, document_id) -> dto.Document:
    d = document_repo.get(_uuid(document_id, DOC_NOT_FOUND))
    if d is None or d.company_id != company_id:
        raise StockNotFound(DOC_NOT_FOUND)
    return d


def _snapshot(x: Optional[dto.StockMapping]) -> Optional[dict]:
    if x is None:
        return None
    return {"description_key": x.description_key,
            "party_id": str(x.party_id) if x.party_id else None,
            "stock_item_id": str(x.stock_item_id) if x.stock_item_id else None}


def _audit(audit_repo: Optional[AuditLogRepo], m: dto.StockMapping, action: str,
           actor, before, after, document_id, description: Optional[str]):
    if audit_repo is None:
        return
    after = dict(after) if after is not None else None
    extra = {"document_id": str(document_id) if document_id else None,
             "description": (description or "")[:sm.RAW_MAX] or None}
    audit_repo.record(
        org_id=m.org_id, company_id=m.company_id, actor_user_id=actor,
        entity_type=ENTITY_MAPPING, entity_id=m.id, action=action,
        before=before, after={**(after or {}), **extra} if after is not None
        else None)


def _claimed(key: str, party_id: Optional[uuid.UUID], index: sm.StockIndex
             ) -> bool:
    """Does any current rule (a party mapping for this party, a company
    mapping, or an exact name match) already decide this description?"""
    if party_id is not None and (party_id, key) in index.party:
        return True
    return key in index.company or index.name_match(key) is not None


# --- T3 ---------------------------------------------------------------------------
_T3_KEYS = {"description", "stock_item_id", "party_id", "document_id"}


def set_mapping(*, body: Any, ctx_loader, perms: set, org_id: uuid.UUID,
                company_id: uuid.UUID, actor_user_id, stock_repo,
                party_repo, document_repo, mapping_repo: StockMappingRepo,
                audit_repo: Optional[AuditLogRepo], user_repo
                ) -> "tuple[dict, Optional[dict]]":
    """T3: upsert one mapping → (row, replaced row | None)."""
    if not isinstance(body, dict):
        raise StockInputError("body must be a JSON object")
    missing = sorted(_T3_KEYS - set(body))
    unknown = sorted(set(body) - _T3_KEYS)
    if unknown:
        raise StockInputError(f"unknown field(s): {', '.join(unknown)}")
    if missing:
        raise StockInputError(f"missing field(s): {', '.join(missing)}")
    raw = body["description"]
    sm.check_raw_description(raw)
    key = sm.description_key(raw)
    if not key:
        raise StockInputError("Description is empty")
    item = (si.company_item(stock_repo, company_id, body["stock_item_id"])
            if body["stock_item_id"] is not None else None)
    party = (_company_party(party_repo, company_id, body["party_id"])
             if body["party_id"] is not None else None)
    doc = (_company_document(document_repo, company_id, body["document_id"])
           if body["document_id"] is not None else None)
    pid = party.id if party else None
    iid = item.id if item else None

    existing = mapping_repo.find(company_id, pid, key)
    if existing is not None and existing.stock_item_id == iid:
        return (mapping_rows([existing], party_repo=party_repo,
                             stock_repo=stock_repo, user_repo=user_repo,
                             company_id=company_id)[0], None)
    if "masters:write" not in perms:
        if existing is not None or _claimed(key, pid, ctx_loader().index):
            raise MappingForbidden(FORBIDDEN_CHANGE)
    res = mapping_repo.upsert(
        org_id=org_id, company_id=company_id, party_id=pid,
        description_key=key, stock_item_id=iid,
        source_document_id=doc.id if doc else None,
        actor_user_id=actor_user_id)
    _audit(audit_repo, res.mapping, ACTION_SET, actor_user_id,
           _snapshot(res.before), _snapshot(res.mapping),
           doc.id if doc else None, raw)
    rows = mapping_rows([res.mapping] + ([res.before] if res.before else []),
                        party_repo=party_repo, stock_repo=stock_repo,
                        user_repo=user_repo, company_id=company_id)
    return rows[0], (rows[1] if res.before else None)


# --- T4 ---------------------------------------------------------------------------
def delete_mapping(*, mapping_id: Any, company_id: uuid.UUID, actor_user_id,
                   mapping_repo: StockMappingRepo,
                   audit_repo: Optional[AuditLogRepo]) -> None:
    x = mapping_repo.get(_uuid(mapping_id, MAPPING_NOT_FOUND))
    if x is None or x.company_id != company_id:
        raise StockNotFound(MAPPING_NOT_FOUND)
    mapping_repo.delete(x.id)
    _audit(audit_repo, x, ACTION_DELETE, actor_user_id, _snapshot(x), None,
           x.source_document_id, None)


# --- T6 ---------------------------------------------------------------------------
_T6_KEYS = {"description_key", "party_scoped", "name", "unit", "hsn_sac",
            "gst_rate"}


def _index(raw: str, what: str) -> int:
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
        raise StockNotFound(f"{what} not found")
    return int(raw)


def create_item_from_line(*, document: dto.Document, invoice_index: str,
                          line_index: str, body: Any, perms: set,
                          org_id: uuid.UUID, company_id: uuid.UUID,
                          actor_user_id, shown_invoices: List[dict],
                          ctx: StockCtx, stock_repo, company_repo,
                          mapping_repo: StockMappingRepo,
                          audit_repo: Optional[AuditLogRepo]
                          ) -> "tuple[dto.StockItem, dto.StockMapping]":
    """T6: item + mapping in one transaction (the caller's)."""
    ii, li = _index(invoice_index, "Invoice"), _index(line_index, "Line")
    if ii >= len(shown_invoices):
        raise StockNotFound("Invoice not found")
    invoice = shown_invoices[ii]
    lines = shown_items(invoice)
    if li >= len(lines):
        raise StockNotFound("Line not found")
    line = lines[li]
    if not isinstance(body, dict):
        raise StockInputError("body must be a JSON object")
    unknown = sorted(set(body) - _T6_KEYS)
    if unknown:
        raise StockInputError(f"unknown field(s): {', '.join(unknown)}")
    if "description_key" not in body:
        raise StockInputError("description_key is required")
    scoped = body.get("party_scoped", False)
    if not isinstance(scoped, bool):
        raise StockInputError("party_scoped must be true or false")
    if not ctx.stock_enabled:
        raise StockConflict(si.STOCK_OFF)

    key = sm.description_key(line.get("description"))
    if body["description_key"] != key:
        raise StockConflict(STALE_READING)
    if not key:
        raise StockInputError(NO_DESCRIPTION_LINE)
    party = ctx.party_for(invoice)
    status = sm.classify_line(line_object(line), party.id if party else None,
                              ctx.index).status
    if status != sm.NEEDS_ITEM and "masters:write" not in perms:
        raise MappingForbidden(FORBIDDEN_CHANGE)
    if scoped and party is None:
        raise StockInputError(NO_PARTY)

    item_body = _item_body(body, line)
    pid = party.id if scoped else None
    # Item first: a name clash (409) raises before anything is written.
    item = si.create_item(stock_repo=stock_repo, company_repo=company_repo,
                          org_id=org_id, company_id=company_id, body=item_body,
                          actor_user_id=actor_user_id, audit_repo=audit_repo)
    res = mapping_repo.upsert(
        org_id=org_id, company_id=company_id, party_id=pid,
        description_key=key, stock_item_id=item.id,
        source_document_id=document.id, actor_user_id=actor_user_id)
    _audit(audit_repo, res.mapping, ACTION_SET, actor_user_id,
           _snapshot(res.before), _snapshot(res.mapping), document.id,
           line.get("description"))
    return item, res.mapping


def _item_body(body: dict, line: dict) -> dict:
    """Item fields from the body, defaulted from the line (plan 0012b T6)."""
    raw_name = body["name"] if body.get("name") is not None else line.get(
        "description")
    if isinstance(raw_name, str):
        try:
            name = sd.normalize_name(raw_name)
        except StockInputError as exc:
            if "at most" in str(exc):
                raise StockInputError(NAME_TOO_LONG) from exc
            raise
    else:
        name = sd.normalize_name(raw_name)
    unit = body.get("unit")
    if unit is None:
        unit = sm.uqc_for(line.get("unit")) or sd.DEFAULT_UNIT
    hsn = body.get("hsn_sac")
    if hsn is None:
        raw = line.get("hsn_sac")
        try:
            hsn = sd.parse_hsn(raw) if isinstance(raw, str) else None
        except StockInputError:
            hsn = None
    rate = body.get("gst_rate")
    if rate is None:
        rate = _line_rate(line.get("gst_rate"))
        if rate is None:
            raise StockInputError(NEEDS_RATE)
    return {"name": name, "unit": unit, "hsn_sac": hsn, "gst_rate": rate}


def _line_rate(raw: Any) -> Optional[str]:
    d = sm._dec(raw)
    return sd.fmt_gst(d) if d is not None and d in sd.GST_RATES else None
