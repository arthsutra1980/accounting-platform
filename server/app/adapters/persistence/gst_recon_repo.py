"""SQL adapter for saved GST reconciliation runs (plan 0018 D, D-C1).

Insert-only: the tables' triggers refuse UPDATE / DELETE. RLS scopes every
statement to the active company; ``users`` (identity plane) is joined only for
the uploader's display name.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Collection, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import gst_recon as g
from app.ports.gst_recon_repo import (NewResult, Run, StoredAction,
                                      StoredResult)

from . import models as m


def _s(v) -> Optional[str]:
    if v is None:
        return None
    return format(v, "f") if isinstance(v, Decimal) else str(v)


def _line_json(ln: g.Line) -> dict:
    return {k: _s(v) for k, v in ln.as_dict().items()}


def _run(x: m.GstReconRun, name: Optional[str] = None) -> Run:
    return Run(id=x.id, org_id=x.org_id, company_id=x.company_id,
               period=x.period, period_from=x.period_from,
               period_to=x.period_to, source_kind=x.source_kind,
               file_name=x.file_name, file_ref=x.file_ref,
               file_sha256=x.file_sha256, config=dict(x.config or {}),
               status=x.status, error=x.error, counts=dict(x.counts or {}),
               created_by=x.created_by, created_at=x.created_at,
               created_by_name=name)


def _portal(x: m.GstReconPortalRow) -> g.PortalInvoice:
    return g.PortalInvoice(
        id=x.id, row_no=x.row_no, sheet=x.sheet, doc_type=x.doc_type,
        supplier_gstin=x.supplier_gstin, supplier_name=x.supplier_name,
        doc_no=x.doc_no, doc_date=x.doc_date, doc_value=x.doc_value,
        place_of_supply=x.place_of_supply, reverse_charge=x.reverse_charge,
        lines=tuple(g.Line.from_dict(d) for d in (x.lines or [])),
        itc_available=x.itc_available, itc_reason=x.itc_reason,
        filing_period=x.filing_period, filing_date=x.filing_date,
        flags=tuple(x.flags or ()))


def _action(x: m.GstReconAction) -> StoredAction:
    return StoredAction(id=x.id, run_id=x.run_id, result_id=x.result_id,
                        action=x.action, voucher_id=x.voucher_id, note=x.note,
                        actor=x.actor, at=x.at)


class SqlGstReconRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _named(self, stmt) -> List[Run]:
        stmt = stmt.add_columns(m.User.name, m.User.email).outerjoin(
            m.User, m.User.id == m.GstReconRun.created_by)
        return [_run(x, name or email) for x, name, email
                in self._s.execute(stmt)]

    def create_run(self, *, run_id: uuid.UUID, org_id: uuid.UUID,
                   company_id: uuid.UUID, period: str, period_from: date,
                   period_to: date, source_kind: str, file_name: str,
                   file_ref: str, file_sha256: str, config: dict,
                   counts: dict, created_by: Optional[uuid.UUID],
                   portal_rows: Sequence[g.PortalInvoice],
                   results: Sequence[NewResult]) -> Run:
        tenant = {"org_id": org_id, "company_id": company_id}
        run = m.GstReconRun(
            id=run_id, **tenant, period=period, period_from=period_from,
            period_to=period_to, source_kind=source_kind, file_name=file_name,
            file_ref=file_ref, file_sha256=file_sha256, config=config,
            status="ready", counts=counts, created_by=created_by)
        self._s.add(run)
        self._s.flush()
        row_ids: Dict[int, uuid.UUID] = {}
        for p in portal_rows:
            rid = uuid.uuid4()
            row_ids[p.row_no] = rid
            self._s.add(m.GstReconPortalRow(
                id=rid, **tenant, run_id=run_id, row_no=p.row_no,
                sheet=p.sheet, doc_type=p.doc_type,
                supplier_gstin=p.supplier_gstin,
                supplier_name=p.supplier_name, doc_no=p.doc_no,
                doc_no_norm=p.doc_no_norm[:64], doc_date=p.doc_date,
                doc_value=p.doc_value, place_of_supply=p.place_of_supply,
                reverse_charge=p.reverse_charge,
                lines=[_line_json(ln) for ln in p.lines],
                itc_available=p.itc_available, itc_reason=p.itc_reason,
                filing_period=p.filing_period, filing_date=p.filing_date,
                flags=list(p.flags)))
        self._s.flush()
        for r in results:
            self._s.add(m.GstReconResult(
                **tenant, run_id=run_id,
                portal_row_id=(row_ids[r.portal_row_no]
                               if r.portal_row_no is not None else None),
                voucher_id=r.voucher_id, outcome=r.outcome,
                match_kind=r.match_kind, diffs=r.diffs, flags=r.flags))
        self._s.flush()
        self._s.refresh(run)
        return _run(run)

    def get_run(self, run_id: uuid.UUID) -> Optional[Run]:
        rows = self._named(select(m.GstReconRun)
                           .where(m.GstReconRun.id == run_id))
        return rows[0] if rows else None

    def lock_run(self, run_id: uuid.UUID) -> Optional[Run]:
        x = self._s.scalar(select(m.GstReconRun)
                           .where(m.GstReconRun.id == run_id)
                           .with_for_update())
        return _run(x) if x is not None else None

    def list_runs(self, company_id: uuid.UUID,
                  period: Optional[str] = None) -> List[Run]:
        R = m.GstReconRun
        stmt = select(R).where(R.company_id == company_id)
        if period is not None:
            stmt = stmt.where(R.period == period)
        return self._named(stmt.order_by(R.created_at.desc(), R.id.desc()))

    def latest_ready_run(self, company_id: uuid.UUID,
                         period: str) -> Optional[Run]:
        R = m.GstReconRun
        rows = self._named(
            select(R).where(R.company_id == company_id, R.period == period,
                            R.status == "ready")
            .order_by(R.created_at.desc(), R.id.desc()).limit(1))
        return rows[0] if rows else None

    def portal_rows(self, run_id: uuid.UUID
                    ) -> Dict[uuid.UUID, g.PortalInvoice]:
        P = m.GstReconPortalRow
        return {x.id: _portal(x) for x in self._s.scalars(
            select(P).where(P.run_id == run_id).order_by(P.row_no))}

    def results(self, run_id: uuid.UUID) -> List[StoredResult]:
        R = m.GstReconResult
        return [StoredResult(id=x.id, portal_row_id=x.portal_row_id,
                             voucher_id=x.voucher_id, outcome=x.outcome,
                             match_kind=x.match_kind,
                             diffs=dict(x.diffs or {}),
                             flags=list(x.flags or []))
                for x in self._s.scalars(select(R).where(R.run_id == run_id))]

    def actions(self, run_id: uuid.UUID) -> List[StoredAction]:
        A = m.GstReconAction
        return [_action(x) for x in self._s.scalars(
            select(A).where(A.run_id == run_id).order_by(A.at, A.id))]

    def add_action(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                   run_id: uuid.UUID, result_id: uuid.UUID, action: str,
                   voucher_id: Optional[uuid.UUID], note: Optional[str],
                   actor: Optional[uuid.UUID]) -> StoredAction:
        x = m.GstReconAction(org_id=org_id, company_id=company_id,
                             run_id=run_id, result_id=result_id, action=action,
                             voucher_id=voucher_id, note=note, actor=actor)
        self._s.add(x)
        self._s.flush()
        self._s.refresh(x)
        return _action(x)

    def paired_elsewhere(self, company_id: uuid.UUID,
                         voucher_ids: Collection[uuid.UUID], *,
                         other_than_period: str) -> set:
        ids = list(set(voucher_ids))
        if not ids:
            return set()
        R, A, Run_ = m.GstReconResult, m.GstReconAction, m.GstReconRun
        ready_other = (select(Run_.id).where(
            Run_.company_id == company_id, Run_.status == "ready",
            Run_.period != other_than_period))
        pairs = self._s.execute(
            select(R.id, R.voucher_id, R.outcome).where(
                R.run_id.in_(ready_other), R.voucher_id.in_(ids),
                R.portal_row_id.is_not(None))).all()
        links = self._s.execute(
            select(A.result_id, A.voucher_id).where(
                A.run_id.in_(ready_other), A.action == g.LINK,
                A.voucher_id.in_(ids))).all()
        result_ids = {r.id for r in pairs if r.outcome == g.SUGGESTED} | {
            x.result_id for x in links}
        latest: Dict[uuid.UUID, m.GstReconAction] = {}
        if result_ids:
            for x in self._s.scalars(select(A).where(
                    A.result_id.in_(result_ids)).order_by(A.at, A.id)):
                latest[x.result_id] = x
        out = set()
        for r in pairs:
            if r.outcome in (g.MATCHED, g.AMOUNT_MISMATCH):
                out.add(r.voucher_id)
            elif r.outcome == g.SUGGESTED and r.id in latest \
                    and latest[r.id].action == g.ACCEPT:
                out.add(r.voucher_id)
        for x in links:
            cur = latest.get(x.result_id)
            if cur is not None and cur.action == g.LINK \
                    and cur.voucher_id == x.voucher_id:
                out.add(x.voucher_id)
        return out
