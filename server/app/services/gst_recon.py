"""GST purchase reconciliation runs (plan 0018 D4, contract D-C3, D-C6, D-C7).

Creates a run from an uploaded portal file — store the file, read it, load the
books in scope, match, save everything in the caller's ONE transaction — and
serves the saved runs: list, detail with the ITC summary, actions, Excel
export, and the ``eligible`` ITC that GSTR-3B uses with
``itc_basis=reconciliation``. Matching and the summary are the pure
``app.domain.gst_recon``; this module only loads and saves through ports.
"""
from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Sequence

from openpyxl import Workbook

from app.domain import gst_recon as g
from app.domain import gst_returns as gr
from app.domain import gstr2a
from app.domain.upload_types import XLSX
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.blob_storage import BlobStorage
from app.ports.gst_recon_repo import GstReconRepo, NewResult, Run
from app.ports.ledger_repo import LedgerRepo
from app.ports.party_repo import PartyRepo
from app.ports.voucher_repo import VoucherRepo

from . import document_storage

AUDIT_ENTITY_RUN = "gst_recon_run"
AUDIT_ENTITY_RESULT = "gst_recon_result"
AUDIT_CREATE = "gst_recon.create"
AUDIT_ACTION = "gst_recon.action"
NOTE_MAX = 2000
PAGE_SIZE_DEFAULT = 50
PAGE_SIZE_MAX = 200


class ReconInputError(ValueError):
    """Bad input (→ 422; message user-facing)."""


class ReconRefused(Exception):
    """Refused for the current state (→ 409; message user-facing)."""


class ReconNotFound(LookupError):
    """Not in the active company (→ 404; message user-facing)."""


@dataclass(frozen=True)
class ReconPorts:
    recon_repo: GstReconRepo
    voucher_repo: VoucherRepo
    ledger_repo: LedgerRepo
    party_repo: PartyRepo
    audit_repo: Optional[AuditLogRepo] = None


# --- books (D-C3) ----------------------------------------------------------------------
def _party(v: dto.Voucher, ledgers, parties):
    for ln in v.lines:
        led = ledgers.get(ln.ledger_id)
        if led is not None and led.party_id is not None:
            party = parties.get(led.party_id)
            return party.name if party is not None else led.name
    return None


def _book(v: dto.Voucher, ledgers, parties) -> g.BookDoc:
    return g.BookDoc(
        voucher_id=v.id, nature=v.nature, date=v.date,
        gstin=(v.party_gstin or "").strip().upper(),
        invoice_no=v.party_invoice_no, number=v.number,
        party_name=_party(v, ledgers, parties),
        lines=tuple(g.Line(rate=x.gst_rate, taxable=x.taxable_value,
                           igst=x.igst, cgst=x.cgst, sgst=x.sgst,
                           cess=x.cess or Decimal("0.00"))
                    for x in v.gst_lines),
        reverse_charge=bool(v.reverse_charge))


def _is_live_book(v: dto.Voucher, contra_ids) -> bool:
    """Posted, not cancelled, not a cancel contra / reversal voucher, and not
    a reversed original (void)."""
    return (v.status == "posted" and v.nature in g.BOOK_NATURES
            and v.id not in contra_ids and v.reverses_voucher_id is None
            and v.reversal_voucher_id is None)


def _maps(ports: ReconPorts, company_id: uuid.UUID):
    ledgers = {x.id: x for x in ports.ledger_repo.list_for_company(company_id)}
    parties = {x.id: x for x in ports.party_repo.list_for_company(company_id)}
    return ledgers, parties


def books_in_scope(ports: ReconPorts, company_id: uuid.UUID,
                   period: gr.Period) -> List[g.BookDoc]:
    raw = ports.voucher_repo.list_gst_period(
        company_id, date_from=g.scope_start(period.start),
        date_to=period.end, natures=g.BOOK_NATURES)
    contra_ids = {v.cancelled_by_voucher_id for v in raw
                  if v.cancelled_by_voucher_id is not None}
    ledgers, parties = _maps(ports, company_id)
    candidates = [_book(v, ledgers, parties) for v in raw
                  if _is_live_book(v, contra_ids)]
    earlier = [b.voucher_id for b in candidates if b.date < period.start]
    matched_before = ports.recon_repo.paired_elsewhere(
        company_id, earlier, other_than_period=period.key)
    return g.select_books(candidates, period_from=period.start,
                          period_to=period.end, matched_before=matched_before)


# --- create (D-C6 POST /runs) ----------------------------------------------------------
def parse_period(key: Optional[str]) -> gr.Period:
    try:
        return gr.parse_period(key)
    except gr.PeriodError as exc:
        raise ReconInputError(str(exc)) from exc


def parse_source_kind(raw: Optional[str]) -> str:
    kind = (raw or g.GSTR2A).strip().lower()
    if kind == g.GSTR2B:
        raise ReconInputError("GSTR-2B files cannot be read yet; upload the "
                              "GSTR-2A download (source_kind gstr2a)")
    if kind != g.GSTR2A:
        raise ReconInputError("source_kind must be gstr2a")
    return kind


def _jsonable(v):
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def create_run(ports: ReconPorts, blobs: BlobStorage, *,
               on_rollback: Callable, org_id: uuid.UUID,
               company_id: uuid.UUID, user_id: Optional[uuid.UUID],
               period_key: Optional[str], source_kind: Optional[str],
               file_name: str, data: bytes, tolerance: Optional[str] = None,
               date_window_days: Optional[str] = None) -> Run:
    """Read, match and save one run. Everything is checked and read before
    anything is written, so a bad request saves nothing; a storage failure
    raises ``BlobStorageError`` for the caller to roll back."""
    period = parse_period(period_key)
    kind = parse_source_kind(source_kind)
    try:
        config = g.parse_config(tolerance, date_window_days)
    except g.ConfigError as exc:
        raise ReconInputError(str(exc)) from exc
    try:
        docs = gstr2a.read_portal(data)
    except gstr2a.PortalFileError as exc:
        raise ReconInputError(f"File {file_name!r} could not be read: {exc}") \
            from exc

    books = books_in_scope(ports, company_id, period)
    results = g.match(docs, books, config)
    counts = g.counts(results, docs)

    run_id = uuid.uuid4()
    ref = blobs.put(document_storage.storage_key(org_id, company_id, run_id,
                                                 XLSX.ext),
                    data, XLSX.content_type)

    def _undo() -> None:
        try:
            blobs.delete(ref, org_id=org_id, company_id=company_id)
        except Exception:  # noqa: BLE001 - must not mask the original failure
            pass

    on_rollback(_undo)
    run = ports.recon_repo.create_run(
        run_id=run_id, org_id=org_id, company_id=company_id,
        period=period.key, period_from=period.start, period_to=period.end,
        source_kind=kind, file_name=file_name, file_ref=ref,
        file_sha256=document_storage.content_digest(data),
        config=config.as_dict(), counts=counts, created_by=user_id,
        portal_rows=docs,
        results=[NewResult(
            portal_row_no=r.portal.row_no if r.portal else None,
            voucher_id=r.book.voucher_id if r.book else None,
            outcome=r.outcome, match_kind=r.match_kind,
            diffs=_jsonable(dict(r.diffs)), flags=list(r.flags))
            for r in results])
    if ports.audit_repo is not None:
        ports.audit_repo.record(
            org_id=org_id, company_id=company_id, actor_user_id=user_id,
            entity_type=AUDIT_ENTITY_RUN, entity_id=run.id,
            action=AUDIT_CREATE,
            after={"period": period.key, "source_kind": kind,
                   "file_name": file_name, "file_sha256": run.file_sha256,
                   "config": config.as_dict(), "counts": counts})
    return ports.recon_repo.get_run(run.id) or run


# --- loading a saved run -------------------------------------------------------------------
@dataclass(frozen=True)
class Loaded:
    run: Run
    results: List[g.Result]
    states: Dict[uuid.UUID, g.SavedAction]
    actions: Dict[uuid.UUID, object]           # result id → latest StoredAction
    linked: Dict[uuid.UUID, g.BookDoc]         # result id → linked voucher
    linked_ids: set


def _get_run(ports: ReconPorts, run_id) -> Run:
    rid = _uuid(run_id, "run id")
    run = ports.recon_repo.get_run(rid) if rid else None
    if run is None:
        raise ReconNotFound("Reconciliation run not found")
    return run


def _uuid(raw, what: str) -> Optional[uuid.UUID]:
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError):
        return None


def _order(r: g.Result):
    if r.portal is not None:
        return (0, r.portal.row_no, date.min, "")
    return (1, 0, r.book.date, r.book.number or "")


def load(ports: ReconPorts, run: Run) -> Loaded:
    rows = ports.recon_repo.portal_rows(run.id)
    stored = ports.recon_repo.results(run.id)
    actions = ports.recon_repo.actions(run.id)
    voucher_ids = {r.voucher_id for r in stored if r.voucher_id} | {
        a.voucher_id for a in actions if a.voucher_id}
    vouchers = ports.voucher_repo.get_many(voucher_ids)
    ledgers, parties = _maps(ports, run.company_id)
    books = {vid: _book(v, ledgers, parties) for vid, v in vouchers.items()}
    results = sorted((g.Result(
        id=s.id, outcome=s.outcome, match_kind=s.match_kind,
        portal=rows.get(s.portal_row_id) if s.portal_row_id else None,
        book=books.get(s.voucher_id) if s.voucher_id else None,
        diffs={k: Decimal(str(v)) for k, v in (s.diffs or {}).items()},
        flags=tuple(s.flags or ())) for s in stored), key=_order)
    latest = {}
    for a in actions:
        latest[a.result_id] = a
    states = {rid: a.saved() for rid, a in latest.items()}
    linked = {rid: books[a.voucher_id] for rid, a in latest.items()
              if a.action == g.LINK and a.voucher_id in books}
    return Loaded(run=run, results=results, states=states, actions=latest,
                  linked=linked,
                  linked_ids={b.voucher_id for b in linked.values()})


# --- payloads ---------------------------------------------------------------------------------
def run_dict(run: Run) -> dict:
    return {"id": run.id, "period": run.period,
            "period_from": run.period_from, "period_to": run.period_to,
            "source_kind": run.source_kind, "file_name": run.file_name,
            "file_sha256": run.file_sha256, "config": run.config,
            "status": run.status, "error": run.error, "counts": run.counts,
            "created_at": run.created_at, "created_by": run.created_by,
            "created_by_name": run.created_by_name}


def _lines(lines) -> List[dict]:
    return [ln.as_dict() for ln in lines]


def portal_dict(p: Optional[g.PortalInvoice]) -> Optional[dict]:
    if p is None:
        return None
    return {"id": p.id, "row_no": p.row_no, "sheet": p.sheet,
            "doc_type": p.doc_type, "supplier_gstin": p.supplier_gstin,
            "supplier_name": p.supplier_name, "doc_no": p.doc_no,
            "doc_date": p.doc_date, "doc_value": p.doc_value,
            "place_of_supply": p.place_of_supply,
            "reverse_charge": p.reverse_charge,
            "itc_available": p.itc_available, "itc_reason": p.itc_reason,
            "filing_period": p.filing_period, "filing_date": p.filing_date,
            "flags": list(p.flags), "lines": _lines(p.lines)}


def book_dict(b: Optional[g.BookDoc]) -> Optional[dict]:
    if b is None:
        return None
    return {"voucher_id": b.voucher_id, "type": b.nature, "number": b.number,
            "date": b.date, "party_name": b.party_name, "gstin": b.gstin,
            "invoice_no": b.invoice_no, "lines": _lines(b.lines),
            "reverse_charge": b.reverse_charge}


def item_dict(r: g.Result, loaded: Loaded) -> dict:
    latest = loaded.actions.get(r.id)
    return {"id": r.id, "outcome": r.outcome, "match_kind": r.match_kind,
            "state": g.effective_state(r, loaded.states, loaded.linked_ids),
            "state_note": latest.note if latest is not None else None,
            "portal": portal_dict(r.portal), "book": book_dict(r.book),
            "linked_book": book_dict(loaded.linked.get(r.id)),
            "diffs": dict(r.diffs) if r.portal and r.book else None,
            "flags": list(r.flags)}


def summary(loaded: Loaded) -> dict:
    return g.summary(loaded.results, loaded.states, loaded.linked)


# --- list / detail (D-C6 GET) -----------------------------------------------------------
def list_runs(ports: ReconPorts, company_id: uuid.UUID,
              period: Optional[str]) -> List[dict]:
    key = parse_period(period).key if period and period.strip() else None
    return [run_dict(r) for r in ports.recon_repo.list_runs(company_id, key)]


def _matches_q(r: g.Result, q: str) -> bool:
    q_up, q_norm = q.upper(), g.normalise_invoice_no(q)
    texts = []
    if r.portal is not None:
        texts += [r.portal.supplier_gstin, r.portal.supplier_name,
                  r.portal.doc_no]
    if r.book is not None:
        texts += [r.book.gstin, r.book.party_name, r.book.number,
                  r.book.invoice_no]
    for t in texts:
        if t and (q_up in t.upper()
                  or (q_norm and q_norm in g.normalise_invoice_no(t))):
            return True
    return False


def _page(raw, default: int, lo: int, hi: int, what: str) -> int:
    if raw is None or str(raw).strip() == "":
        return default
    s = str(raw).strip()
    if not s.isdigit() or not lo <= int(s) <= hi:
        raise ReconInputError(f"{what} must be a whole number from {lo} "
                              f"to {hi}")
    return int(s)


def detail(ports: ReconPorts, run_id, *, outcome: Optional[str] = None,
           flag: Optional[str] = None, q: Optional[str] = None,
           page=None, page_size=None) -> dict:
    if outcome and outcome not in g.OUTCOMES:
        raise ReconInputError(f"outcome must be one of "
                              f"{', '.join(g.OUTCOMES)}")
    if flag and flag not in g.FLAGS:
        raise ReconInputError(f"flag must be one of {', '.join(g.FLAGS)}")
    page_no = _page(page, 1, 1, 10 ** 6, "page")
    size = _page(page_size, PAGE_SIZE_DEFAULT, 1, PAGE_SIZE_MAX, "page_size")
    loaded = load(ports, _get_run(ports, run_id))
    items = loaded.results
    if outcome:
        items = [r for r in items if r.outcome == outcome]
    if flag:
        items = [r for r in items if flag in r.flags]
    if q and q.strip():
        items = [r for r in items if _matches_q(r, q.strip())]
    start = (page_no - 1) * size
    return {"run": run_dict(loaded.run), "summary": summary(loaded),
            "results": {"items": [item_dict(r, loaded)
                                  for r in items[start:start + size]],
                        "total": len(items)}}


# --- actions (D-C6 POST …/actions) -------------------------------------------------------
def record_action(ports: ReconPorts, run_id, result_id, *,
                  org_id: uuid.UUID, company_id: uuid.UUID,
                  user_id: Optional[uuid.UUID], action: Optional[str],
                  note: Optional[str], voucher_id: Optional[str]) -> dict:
    run = _get_run(ports, run_id)
    ports.recon_repo.lock_run(run.id)          # one action at a time per run
    loaded = load(ports, run)
    rid = _uuid(result_id, "result id")
    result = next((r for r in loaded.results if r.id == rid), None)
    if result is None:
        raise ReconNotFound("Result not found in this run")
    note = (note or "").strip() or None
    if note and len(note) > NOTE_MAX:
        raise ReconInputError(f"note must be at most {NOTE_MAX} characters")
    vid = None
    if voucher_id not in (None, ""):
        vid = _uuid(voucher_id, "voucher id")
        if vid is None:
            raise ReconInputError("voucher_id must be a voucher id")
    try:
        g.check_action(result.outcome, action or "", note=note,
                       voucher_id=vid)
    except g.ActionInvalid as exc:
        raise ReconInputError(str(exc)) from exc
    except g.ActionRefused as exc:
        raise ReconRefused(str(exc)) from exc

    if action == g.LINK:
        v = ports.voucher_repo.get_many([vid]).get(vid)
        if v is None:
            raise ReconNotFound("Voucher not found")
        if not _is_live_book(v, set()):
            raise ReconRefused("Only a posted Purchase or Debit Note that is "
                               "not cancelled or reversed can be linked")
        ledgers, parties = _maps(ports, company_id)
        others = {k: s for k, s in loaded.states.items() if k != result.id}
        reason = g.link_refusal(result.portal, _book(v, ledgers, parties),
                                g.taken_vouchers(loaded.results, others))
        if reason:
            raise ReconRefused(reason)
    else:
        vid = None

    saved = ports.recon_repo.add_action(
        org_id=org_id, company_id=company_id, run_id=run.id,
        result_id=result.id, action=action, voucher_id=vid, note=note,
        actor=user_id)
    if ports.audit_repo is not None:
        ports.audit_repo.record(
            org_id=org_id, company_id=company_id, actor_user_id=user_id,
            entity_type=AUDIT_ENTITY_RESULT, entity_id=result.id,
            action=AUDIT_ACTION,
            before={"state": g.effective_state(result, loaded.states,
                                               loaded.linked_ids)},
            after={"run_id": str(run.id), "action": action, "note": note,
                   "voucher_id": str(vid) if vid else None})
    fresh = load(ports, run)
    item = next(r for r in fresh.results if r.id == result.id)
    return {"action": {"id": saved.id, "result_id": saved.result_id,
                       "action": saved.action, "voucher_id": saved.voucher_id,
                       "note": saved.note, "actor": saved.actor,
                       "at": saved.at},
            "result": item_dict(item, fresh), "summary": summary(fresh)}


# --- 3B (D-C7) -----------------------------------------------------------------------------
def eligible_for_3b(ports: ReconPorts, company_id: uuid.UUID,
                    period: gr.Period):
    """``(run, eligible heads)`` from the latest ready run for the period.
    Raises ``ReconRefused`` when there is none."""
    run = ports.recon_repo.latest_ready_run(company_id, period.key)
    if run is None:
        raise ReconRefused("No reconciliation run for this period")
    loaded = load(ports, run)
    return run, g.summary(loaded.results, loaded.states, loaded.linked,
                          forward_only=True)["eligible"]


# --- Excel (D-C6 GET /runs/{id}.xlsx) -----------------------------------------------------
_SHEETS = ((g.MATCHED, "Matched"), (g.AMOUNT_MISMATCH, "Amount mismatch"),
           (g.MISSING_IN_PORTAL, "Not in portal"),
           (g.MISSING_IN_BOOKS, "Not in books"), (g.SUGGESTED, "Suggested"))
_HEADER = ["Supplier GSTIN", "Supplier name", "Portal doc type",
           "Portal doc no.", "Portal doc date", "Portal taxable",
           "Portal IGST", "Portal CGST", "Portal SGST", "Portal cess",
           "Voucher", "Voucher date", "Party", "Supplier invoice no.",
           "Book taxable", "Book IGST", "Book CGST", "Book SGST", "Book cess",
           "Diff taxable", "Diff IGST", "Diff CGST", "Diff SGST",
           "Diff cess", "Match", "State", "Note", "Flags"]


def _num(v: Optional[Decimal]):
    return float(v) if v is not None else None


def xlsx(ports: ReconPorts, run_id) -> tuple:
    loaded = load(ports, _get_run(ports, run_id))
    wb = Workbook()
    wb.remove(wb.active)
    for outcome, title in _SHEETS:
        ws = wb.create_sheet(title)
        ws.append(_HEADER)
        for r in loaded.results:
            if r.outcome != outcome:
                continue
            p, b = r.portal, r.book
            pt = g.totals(p.lines) if p else {}
            bt = g.totals(b.lines) if b else {}
            latest = loaded.actions.get(r.id)
            ws.append([
                (p.supplier_gstin if p else b.gstin),
                (p.supplier_name if p else b.party_name),
                p.doc_type if p else None, p.doc_no if p else None,
                p.doc_date if p else None,
                *[_num(pt.get(k)) for k in g.AMOUNTS],
                b.number if b else None, b.date if b else None,
                b.party_name if b else None, b.invoice_no if b else None,
                *[_num(bt.get(k)) for k in g.AMOUNTS],
                *[_num(r.diffs.get(k)) if p and b else None
                  for k in g.AMOUNTS],
                r.match_kind,
                g.effective_state(r, loaded.states, loaded.linked_ids),
                latest.note if latest is not None else None,
                ", ".join(r.flags)])
    buf = io.BytesIO()
    wb.save(buf)
    run = loaded.run
    return buf.getvalue(), f"GST_Recon_{run.period}_{str(run.id)[:8]}.xlsx"
