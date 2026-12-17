"""SQLAlchemy adapters for the identity + document repository ports (ADR-0013).

Each adapter wraps the request's ``Session`` (handed in by ``deps.py``) and is
the only place the ORM models are touched; it maps ORM rows to the ORM-free DTOs
the ports are typed with (P3). Tenant-data queries (``documents``) run under the
request's RLS context, so the document adapter does not re-filter by tenant —
Postgres already has (ADR-0018).

Writes flush (and refresh for DB-generated columns) so the returned DTO carries
the real id / timestamps; the request's transaction commits in ``get_db``.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import EllipsisType
from typing import Collection, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, case, func, null, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, selectinload

from app.domain import document_status, gst_detail, user_status
from app.domain import retention as retention_rules
from app.domain.clients import fill_state_code
from app.domain.coa import CODE_OPENING_BALANCE
from app.domain.numbering import format_voucher_number
from app.ports import dto
from app.ports.account_group_repo import (AccountGroupInUse,
                                          DuplicateAccountGroupName)
from app.ports.company_repo import DuplicateGSTIN
from app.ports.ledger_entry_repo import (DayBookRow, LedgerBalance,
                                         LedgerEntryInput, NamedEntry,
                                         StatementLine)
from app.ports.ledger_repo import DuplicateLedgerName, LedgerInUse, LedgerUsage
from app.ports.party_repo import DuplicatePartyGstin, DuplicatePartyName
from app.ports.retention_repo import RetentionContext, StampedDocument
from app.ports.stock_group_repo import DuplicateStockGroupName, StockGroupInUse
from app.ports.stock_mapping_repo import UpsertResult
from app.ports.stock_repo import (DuplicateStockItemName, ItemLineInput,
                                  ItemTotals, MovementRow, StockEntryInput,
                                  StockItemInUse)
from app.ports.voucher_repo import (DraftLineInput, DuplicateVoucherSource,
                                    GstDetailInput)

from . import models as m


def _violated(exc: IntegrityError) -> str:
    """The name of the constraint/index an IntegrityError violated ('' if the
    driver does not say)."""
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    return getattr(diag, "constraint_name", None) or ""


# ---------------------------------------------------------------------------
# ORM -> DTO mappers
# ---------------------------------------------------------------------------
def _cancel_contra_ids():
    """The ids of cancellation contras: every voucher's
    ``cancelled_by_voucher_id`` (uncorrelated, so evaluated once)."""
    other = aliased(m.Voucher)
    return (select(other.cancelled_by_voucher_id)
            .where(other.cancelled_by_voucher_id.is_not(None)))


def _org(o: m.Organization) -> dto.Org:
    return dto.Org(id=o.id, name=o.name, org_type=o.org_type, pan=o.pan,
                   address=o.address, created_at=o.created_at,
                   document_retention_years=o.document_retention_years,
                   status=o.status, suspended_at=o.suspended_at,
                   suspended_by=o.suspended_by,
                   suspension_reason=o.suspension_reason)


def _company(c: m.Company) -> dto.Company:
    return dto.Company(
        id=c.id, org_id=c.org_id, name=c.name, gstin=c.gstin,
        state_code=c.state_code, pan=c.pan,
        registration_type=c.registration_type, address=c.address,
        pincode=c.pincode, stock_enabled=c.stock_enabled, fy_start=c.fy_start,
        created_at=c.created_at,
        gst_filing_frequency=c.gst_filing_frequency or "monthly",
        document_retention_years=c.document_retention_years,
        storage_limit_mode=c.storage_limit_mode or "default",
        storage_limit_bytes=c.storage_limit_bytes)


def _user(u: m.User) -> dto.User:
    return dto.User(id=u.id, email=u.email, google_sub=u.google_sub,
                    name=u.name, status=u.status,
                    is_platform_admin=u.is_platform_admin,
                    suspended_at=u.suspended_at, suspended_by=u.suspended_by,
                    suspension_reason=u.suspension_reason,
                    created_at=u.created_at)


def _platform_audit(a: m.PlatformAuditLog) -> dto.PlatformAuditLog:
    return dto.PlatformAuditLog(
        id=a.id, created_at=a.created_at, actor_user_id=a.actor_user_id,
        actor_label=a.actor_label, action=a.action, target_type=a.target_type,
        target_id=a.target_id, reason=a.reason, before_json=a.before_json,
        after_json=a.after_json)


def _membership(x: m.Membership) -> dto.Membership:
    return dto.Membership(id=x.id, user_id=x.user_id, org_id=x.org_id,
                          company_id=x.company_id, role=x.role, status=x.status)


def _invitation(i: m.UserInvitation) -> dto.Invitation:
    return dto.Invitation(id=i.id, org_id=i.org_id, email=i.email,
                          grants=list(i.grants or []), token_hash=i.token_hash,
                          status=i.status, expires_at=i.expires_at,
                          invited_by=i.invited_by)


def _voucher_line(ln: m.VoucherLine) -> dto.VoucherLine:
    return dto.VoucherLine(
        id=ln.id, org_id=ln.org_id, company_id=ln.company_id,
        voucher_id=ln.voucher_id, ledger_id=ln.ledger_id, line_no=ln.line_no,
        debit=ln.debit, credit=ln.credit, narration=ln.narration,
        bill_ref=ln.bill_ref, bill_type=ln.bill_type,
        cost_centre_id=ln.cost_centre_id)


def _voucher(v: m.Voucher) -> dto.Voucher:
    return dto.Voucher(
        id=v.id, org_id=v.org_id, company_id=v.company_id, fy_id=v.fy_id,
        voucher_type_id=v.voucher_type_id, number=v.number, date=v.date,
        status=v.status, narration=v.narration, source=v.source,
        source_document_id=v.source_document_id,
        source_item_key=v.source_item_key,
        cancelled_by_voucher_id=v.cancelled_by_voucher_id,
        reverses_voucher_id=v.reverses_voucher_id,
        reversal_voucher_id=v.reversal_voucher_id, created_by=v.created_by,
        posted_by=v.posted_by, posted_at=v.posted_at, created_at=v.created_at,
        lines=[_voucher_line(ln) for ln in v.lines],
        items=[_voucher_item_line(x) for x in v.items],
        party_invoice_no=v.party_invoice_no,
        party_invoice_date=v.party_invoice_date,
        external_invoice_no=v.external_invoice_no,
        place_of_supply=v.place_of_supply, party_gstin=v.party_gstin,
        gst_detail_status=v.gst_detail_status,
        gst_lines=[_voucher_gst_line(x) for x in v.gst_lines],
        nature=v.voucher_type.nature if v.voucher_type is not None else None,
        against_voucher_id=v.against_voucher_id,
        against_voucher_number=(v.against_voucher.number
                                if v.against_voucher_id is not None
                                and v.against_voucher is not None else None),
        original_invoice_no=v.original_invoice_no,
        original_invoice_date=v.original_invoice_date,
        note_reason=v.note_reason, reverse_charge=bool(v.reverse_charge))


def _voucher_gst_line(x: m.VoucherGstLine) -> dto.VoucherGstLine:
    return dto.VoucherGstLine(
        line_no=x.line_no, hsn_sac=x.hsn_sac, gst_rate=x.gst_rate,
        taxable_value=x.taxable_value, igst=x.igst, cgst=x.cgst, sgst=x.sgst,
        cess=x.cess, qty=x.qty, uqc=x.uqc)


def _voucher_item_line(x: m.VoucherItemLine) -> dto.VoucherItemLine:
    return dto.VoucherItemLine(
        id=x.id, voucher_id=x.voucher_id, line_no=x.line_no,
        stock_item_id=x.stock_item_id, qty=x.qty, unit=x.unit, rate=x.rate,
        value=x.value, gst_rate=x.gst_rate, is_contra=x.is_contra,
        offsets_item_line_id=x.offsets_item_line_id,
        item_name=x.stock_item.name if x.stock_item is not None else None,
        cess_rate=x.cess_rate)


def _stock_item(x: m.StockItem) -> dto.StockItem:
    return dto.StockItem(
        id=x.id, org_id=x.org_id, company_id=x.company_id, name=x.name,
        unit=x.unit, hsn_sac=x.hsn_sac, gst_rate=x.gst_rate,
        reorder_level=x.reorder_level, created_by=x.created_by,
        created_at=x.created_at, group_id=x.group_id,
        group_name=x.group_name, cess_rate=x.cess_rate)


def _stock_group(x: m.StockGroup) -> dto.StockGroup:
    return dto.StockGroup(
        id=x.id, org_id=x.org_id, company_id=x.company_id,
        parent_id=x.parent_id, name=x.name, hsn_sac=x.hsn_sac,
        gst_rate=x.gst_rate, cess_rate=x.cess_rate)


def _stock_mapping(x: m.StockItemMapping) -> dto.StockMapping:
    return dto.StockMapping(
        id=x.id, org_id=x.org_id, company_id=x.company_id, party_id=x.party_id,
        description_key=x.description_key, stock_item_id=x.stock_item_id,
        source_document_id=x.source_document_id, created_by=x.created_by,
        created_at=x.created_at, updated_by=x.updated_by,
        updated_at=x.updated_at)


def _stock_entry(e: m.StockEntry) -> dto.StockEntry:
    return dto.StockEntry(
        id=e.id, org_id=e.org_id, company_id=e.company_id, fy_id=e.fy_id,
        voucher_id=e.voucher_id, voucher_item_line_id=e.voucher_item_line_id,
        stock_item_id=e.stock_item_id, entry_date=e.entry_date, kind=e.kind,
        qty=e.qty, value=e.value, offsets_entry_id=e.offsets_entry_id)


def _ledger_entry(e: m.LedgerEntry) -> dto.LedgerEntry:
    return dto.LedgerEntry(
        id=e.id, org_id=e.org_id, company_id=e.company_id, fy_id=e.fy_id,
        voucher_id=e.voucher_id, ledger_id=e.ledger_id, period_id=e.period_id,
        line_no=e.line_no, entry_date=e.entry_date, debit=e.debit,
        credit=e.credit, narration=e.narration, bill_ref=e.bill_ref,
        bill_type=e.bill_type, cost_centre_id=e.cost_centre_id,
        posted_by=e.posted_by, posted_at=e.posted_at)


def _audit_log(a: m.AuditLog) -> dto.AuditLog:
    return dto.AuditLog(
        id=a.id, org_id=a.org_id, company_id=a.company_id,
        actor_user_id=a.actor_user_id, entity_type=a.entity_type,
        entity_id=a.entity_id, action=a.action, before_json=a.before_json,
        after_json=a.after_json, reason=a.reason, created_at=a.created_at)


def _document(d: m.Document) -> dto.Document:
    return dto.Document(id=d.id, org_id=d.org_id, company_id=d.company_id,
                        filename=d.filename, storage_ref=d.storage_ref,
                        kind=d.kind, extraction_json=d.extraction_json,
                        status=d.status, created_by=d.created_by,
                        created_at=d.created_at,
                        content_sha256=d.content_sha256,
                        byte_size=d.byte_size, content_type=d.content_type,
                        extraction_attempts=d.extraction_attempts,
                        party_gstin=d.party_gstin,
                        invoice_number=d.invoice_number,
                        discarded_at=d.discarded_at,
                        retain_until=d.retain_until,
                        retention_class=d.retention_class,
                        original_deleted_at=d.original_deleted_at)


def _financial_year(f: m.FinancialYear) -> dto.FinancialYear:
    return dto.FinancialYear(id=f.id, org_id=f.org_id, company_id=f.company_id,
                             start_date=f.start_date, end_date=f.end_date,
                             label=f.label, status=f.status)


def _financial_period(p: m.FinancialPeriod) -> dto.FinancialPeriod:
    return dto.FinancialPeriod(
        id=p.id, org_id=p.org_id, company_id=p.company_id, fy_id=p.fy_id,
        month=p.month, status=p.status, locked_by=p.locked_by,
        locked_at=p.locked_at)


def _account_group(g: m.AccountGroup) -> dto.AccountGroup:
    return dto.AccountGroup(id=g.id, org_id=g.org_id, company_id=g.company_id,
                            parent_id=g.parent_id, name=g.name, nature=g.nature,
                            is_system=g.is_system)


def _party(p: m.Party) -> dto.Party:
    return dto.Party(id=p.id, org_id=p.org_id, company_id=p.company_id,
                     name=p.name, party_type=p.party_type, gstin=p.gstin,
                     state_code=p.state_code, pan=p.pan, address=p.address,
                     pincode=p.pincode, registration_type=p.registration_type,
                     reverse_charge_default=bool(p.reverse_charge_default))


def _ledger(x: m.Ledger) -> dto.Ledger:
    return dto.Ledger(id=x.id, org_id=x.org_id, company_id=x.company_id,
                      account_group_id=x.account_group_id, party_id=x.party_id,
                      name=x.name, code=x.code, is_system=x.is_system)


def _voucher_type(v: m.VoucherType) -> dto.VoucherType:
    return dto.VoucherType(id=v.id, org_id=v.org_id, company_id=v.company_id,
                           name=v.name, code=v.code, nature=v.nature,
                           number_prefix=v.number_prefix,
                           number_width=v.number_width, is_system=v.is_system)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------
class SqlUserRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, user_id: uuid.UUID) -> Optional[dto.User]:
        u = self._s.get(m.User, user_id)
        return _user(u) if u else None

    def get_many(self, user_ids) -> Dict[uuid.UUID, dto.User]:
        ids = list(set(user_ids))
        if not ids:
            return {}
        return {u.id: _user(u) for u in self._s.scalars(
            select(m.User).where(m.User.id.in_(ids)))}

    def get_by_google_sub(self, google_sub: str) -> Optional[dto.User]:
        u = self._s.scalar(select(m.User).where(m.User.google_sub == google_sub))
        return _user(u) if u else None

    def get_by_email(self, email: str) -> Optional[dto.User]:
        u = self._s.scalar(
            select(m.User).where(m.User.email == email.strip().lower()))
        return _user(u) if u else None

    def create(self, *, email: str, google_sub: Optional[str] = None,
               name: Optional[str] = None, status: str = "active") -> dto.User:
        u = m.User(email=email.strip().lower(), google_sub=google_sub,
                   name=name, status=status)
        self._s.add(u)
        self._s.flush()
        return _user(u)

    def bind_google(self, user_id: uuid.UUID, *, google_sub: str,
                    name: Optional[str] = None) -> dto.User:
        u = self._s.get(m.User, user_id)
        if u is None:
            raise LookupError(f"user {user_id} not found")
        u.google_sub = google_sub
        if name:
            u.name = name
        if u.status not in user_status.BLOCKED:     # plan 0023: stays blocked
            u.status = "active"
        self._s.flush()
        return _user(u)

    def set_status(self, user_id: uuid.UUID, status: str) -> dto.User:
        u = self._s.get(m.User, user_id)
        if u is None:
            raise LookupError(f"user {user_id} not found")
        u.status = status
        self._s.flush()
        return _user(u)

    def _row(self, user_id: uuid.UUID) -> m.User:
        u = self._s.get(m.User, user_id)
        if u is None:
            raise LookupError(f"user {user_id} not found")
        return u

    def suspend(self, user_id: uuid.UUID, *, by: Optional[uuid.UUID],
                reason: str) -> dto.User:
        u = self._row(user_id)
        u.status = "suspended"
        u.suspended_at = func.now()
        u.suspended_by = by
        u.suspension_reason = reason
        self._s.flush()
        self._s.refresh(u)
        return _user(u)

    def reactivate(self, user_id: uuid.UUID, *, status: str) -> dto.User:
        u = self._row(user_id)
        u.status = status
        u.suspended_at = u.suspended_by = u.suspension_reason = None
        self._s.flush()
        return _user(u)

    def set_platform_admin(self, user_id: uuid.UUID, value: bool) -> dto.User:
        u = self._row(user_id)
        u.is_platform_admin = value
        self._s.flush()
        return _user(u)

    def list_platform_admins(self, *, for_update: bool = False
                             ) -> List[dto.User]:
        stmt = (select(m.User).where(m.User.is_platform_admin)
                .order_by(m.User.email))
        if for_update:
            stmt = stmt.with_for_update().execution_options(
                populate_existing=True)
        return [_user(u) for u in self._s.scalars(stmt)]


# ---------------------------------------------------------------------------
# Platform audit log (identity plane, append-only)
# ---------------------------------------------------------------------------
class SqlPlatformAuditRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def record(self, *, actor_user_id: Optional[uuid.UUID], actor_label: str,
               action: str, target_type: str, target_id: uuid.UUID,
               reason: Optional[str] = None,
               before: Optional[dict] = None,
               after: Optional[dict] = None) -> dto.PlatformAuditLog:
        a = m.PlatformAuditLog(
            actor_user_id=actor_user_id, actor_label=actor_label[:64],
            action=action, target_type=target_type, target_id=target_id,
            reason=reason, before_json=before, after_json=after)
        self._s.add(a)
        self._s.flush()
        self._s.refresh(a)
        return _platform_audit(a)

    def list(self, *, target_type: Optional[str] = None,
             target_id: Optional[uuid.UUID] = None,
             actor_user_id: Optional[uuid.UUID] = None,
             action: Optional[str] = None,
             since: Optional[datetime] = None,
             until: Optional[datetime] = None,
             limit: int = 50,
             offset: int = 0) -> Tuple[List[dto.PlatformAuditLog], int]:
        """Newest first; returns (the page, the total matching)."""
        log = m.PlatformAuditLog
        where = []
        if target_type:
            where.append(log.target_type == target_type)
        if target_id is not None:
            where.append(log.target_id == target_id)
        if actor_user_id is not None:
            where.append(log.actor_user_id == actor_user_id)
        if action:
            where.append(log.action == action)
        if since is not None:
            where.append(log.created_at >= since)
        if until is not None:
            where.append(log.created_at <= until)
        total = self._s.scalar(
            select(func.count()).select_from(log).where(*where))
        rows = self._s.scalars(
            select(log).where(*where)
            .order_by(log.created_at.desc(), log.id.desc())
            .limit(limit).offset(offset))
        return [_platform_audit(a) for a in rows], total


# ---------------------------------------------------------------------------
# Organization
# ---------------------------------------------------------------------------
class SqlOrgRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, org_id: uuid.UUID) -> Optional[dto.Org]:
        o = self._s.get(m.Organization, org_id)
        return _org(o) if o else None

    def create(self, *, name: str, org_type: str = "business",
               pan: Optional[str] = None, address: Optional[str] = None) -> dto.Org:
        o = m.Organization(name=name.strip(), org_type=org_type, pan=pan,
                           address=address)
        self._s.add(o)
        self._s.flush()
        self._s.refresh(o)
        return _org(o)

    def list_for_user(self, user_id: uuid.UUID) -> List[dto.Org]:
        stmt = (select(m.Organization)
                .join(m.Membership, m.Membership.org_id == m.Organization.id)
                .where(m.Membership.user_id == user_id,
                       m.Membership.status == "active")
                .distinct()
                .order_by(m.Organization.name))
        return [_org(o) for o in self._s.scalars(stmt)]

    def _row(self, org_id: uuid.UUID) -> m.Organization:
        o = self._s.get(m.Organization, org_id)
        if o is None:
            raise LookupError(f"organization {org_id} not found")
        return o

    def suspend(self, org_id: uuid.UUID, *, by: Optional[uuid.UUID],
                reason: str) -> dto.Org:
        o = self._row(org_id)
        o.status = "suspended"
        o.suspended_at = func.now()
        o.suspended_by = by
        o.suspension_reason = reason
        self._s.flush()
        self._s.refresh(o)
        return _org(o)

    def reactivate(self, org_id: uuid.UUID) -> dto.Org:
        o = self._row(org_id)
        o.status = "active"
        o.suspended_at = o.suspended_by = o.suspension_reason = None
        self._s.flush()
        self._s.refresh(o)
        return _org(o)


# ---------------------------------------------------------------------------
# Company
# ---------------------------------------------------------------------------
_COMPANY_FIELDS = ("name", "gstin", "state_code", "pan", "registration_type",
                   "address", "pincode", "stock_enabled", "fy_start",
                   "gst_filing_frequency")


def _coerce_company_data(data: Dict) -> Dict:
    """Normalise an inbound company dict: upper GSTIN/PAN, fill state from GSTIN,
    parse fy_start, coerce stock_enabled — the Phase-0 clients normalisation."""
    d = dict(data)
    if "gstin" in d and d["gstin"] is not None:
        d["gstin"] = str(d["gstin"]).strip().upper()
    if "pan" in d and d["pan"] is not None:
        d["pan"] = str(d["pan"]).strip().upper()
    if "name" in d and d["name"] is not None:
        d["name"] = str(d["name"]).strip()
    d = fill_state_code(d)
    fy = d.get("fy_start")
    if isinstance(fy, str):
        d["fy_start"] = date.fromisoformat(fy[:10]) if fy.strip() else None
    if "stock_enabled" in d:
        d["stock_enabled"] = bool(d["stock_enabled"])
    return {k: v for k, v in d.items() if k in _COMPANY_FIELDS}


class SqlCompanyRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, company_id: uuid.UUID) -> Optional[dto.Company]:
        c = self._s.get(m.Company, company_id)
        return _company(c) if c else None

    def list_all(self) -> List[dto.Company]:
        stmt = select(m.Company).order_by(m.Company.id)
        return [_company(c) for c in self._s.scalars(stmt)]

    def set_storage_limit(self, company_id: uuid.UUID, *, mode: str,
                          limit_bytes: Optional[int]) -> dto.Company:
        c = self._s.get(m.Company, company_id)
        c.storage_limit_mode = mode
        c.storage_limit_bytes = limit_bytes
        self._s.flush()
        return _company(c)

    def list_in_active_orgs(self) -> List[dto.Company]:
        stmt = (select(m.Company).join(
            m.Organization, m.Organization.id == m.Company.org_id)
            .where(m.Organization.status == "active").order_by(m.Company.id))
        return [_company(c) for c in self._s.scalars(stmt)]

    def list_for_org(self, org_id: uuid.UUID) -> List[dto.Company]:
        stmt = (select(m.Company).where(m.Company.org_id == org_id)
                .order_by(m.Company.name))
        return [_company(c) for c in self._s.scalars(stmt)]

    def find_by_gstin(self, org_id: uuid.UUID, gstin: str) -> Optional[dto.Company]:
        g = (gstin or "").strip().upper()
        if not g:
            return None
        c = self._s.scalar(select(m.Company).where(
            m.Company.org_id == org_id, m.Company.gstin == g))
        return _company(c) if c else None

    def create(self, org_id: uuid.UUID, data: Dict) -> dto.Company:
        fields = _coerce_company_data(data)
        c = m.Company(org_id=org_id, **fields)
        # A SAVEPOINT so a duplicate-GSTIN clash rolls back only this INSERT,
        # leaving the request's outer transaction usable (the API maps the
        # exception to a 409 and the transaction can still commit other work).
        try:
            with self._s.begin_nested():
                self._s.add(c)
                self._s.flush()
        except IntegrityError as exc:
            raise DuplicateGSTIN(
                f"A company with GSTIN {fields.get('gstin')} already exists in "
                f"this organization.") from exc
        self._s.refresh(c)
        return _company(c)

    def update(self, company_id: uuid.UUID, data: Dict) -> Optional[dto.Company]:
        c = self._s.get(m.Company, company_id)
        if c is None:
            return None
        gstin = str(data.get("gstin") or c.gstin)
        try:
            with self._s.begin_nested():
                for k, v in _coerce_company_data(data).items():
                    setattr(c, k, v)
                self._s.flush()
        except IntegrityError as exc:
            raise DuplicateGSTIN(
                f"Another company already has GSTIN {gstin} in this "
                f"organization.") from exc
        return _company(c)


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------
class SqlMembershipRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, membership_id: uuid.UUID) -> Optional[dto.Membership]:
        x = self._s.get(m.Membership, membership_id)
        return _membership(x) if x else None

    def create(self, *, user_id: uuid.UUID, org_id: uuid.UUID,
               company_id: Optional[uuid.UUID], role: str,
               status: str = "active") -> dto.Membership:
        x = m.Membership(user_id=user_id, org_id=org_id, company_id=company_id,
                         role=role, status=status)
        self._s.add(x)
        self._s.flush()
        return _membership(x)

    def list_for_user(self, user_id: uuid.UUID,
                      status: Optional[str] = None) -> List[dto.Membership]:
        stmt = select(m.Membership).where(m.Membership.user_id == user_id)
        if status is not None:
            stmt = stmt.where(m.Membership.status == status)
        return [_membership(x) for x in self._s.scalars(stmt)]

    def list_for_org(self, org_id: uuid.UUID) -> List[dto.Membership]:
        stmt = select(m.Membership).where(m.Membership.org_id == org_id)
        return [_membership(x) for x in self._s.scalars(stmt)]

    def list_for_user_in_org(self, user_id: uuid.UUID,
                             org_id: uuid.UUID) -> List[dto.Membership]:
        stmt = select(m.Membership).where(
            m.Membership.user_id == user_id, m.Membership.org_id == org_id)
        return [_membership(x) for x in self._s.scalars(stmt)]

    def activate_for_user_in_org(self, user_id: uuid.UUID,
                                 org_id: uuid.UUID) -> List[dto.Membership]:
        self._s.execute(
            update(m.Membership)
            .where(m.Membership.user_id == user_id,
                   m.Membership.org_id == org_id,
                   m.Membership.status == "invited")
            .values(status="active"))
        self._s.flush()
        return self.list_for_user_in_org(user_id, org_id)

    def set_status(self, membership_id: uuid.UUID, status: str) -> dto.Membership:
        x = self._s.get(m.Membership, membership_id)
        if x is None:
            raise LookupError(f"membership {membership_id} not found")
        x.status = status
        self._s.flush()
        return _membership(x)

    def reassign(self, membership_id: uuid.UUID, *, role: Optional[str] = None,
                 company_id: Optional[uuid.UUID] = None) -> dto.Membership:
        x = self._s.get(m.Membership, membership_id)
        if x is None:
            raise LookupError(f"membership {membership_id} not found")
        if role is not None:
            x.role = role
        if company_id is not None:
            x.company_id = company_id
        self._s.flush()
        return _membership(x)


# ---------------------------------------------------------------------------
# Invitation
# ---------------------------------------------------------------------------
class SqlInvitationRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, invitation_id: uuid.UUID) -> Optional[dto.Invitation]:
        i = self._s.get(m.UserInvitation, invitation_id)
        return _invitation(i) if i else None

    def get_by_token_hash(self, token_hash: str) -> Optional[dto.Invitation]:
        i = self._s.scalar(select(m.UserInvitation).where(
            m.UserInvitation.token_hash == token_hash))
        return _invitation(i) if i else None

    def list_for_org(self, org_id: uuid.UUID) -> List[dto.Invitation]:
        stmt = (select(m.UserInvitation)
                .where(m.UserInvitation.org_id == org_id)
                .order_by(m.UserInvitation.created_at.desc()))
        return [_invitation(i) for i in self._s.scalars(stmt)]

    def list_by_email(self, email: str,
                      status: Optional[str] = None) -> List[dto.Invitation]:
        stmt = select(m.UserInvitation).where(
            m.UserInvitation.email == email.strip().lower())
        if status is not None:
            stmt = stmt.where(m.UserInvitation.status == status)
        return [_invitation(i) for i in self._s.scalars(stmt)]

    def find_pending(self, org_id: uuid.UUID,
                     email: str) -> Optional[dto.Invitation]:
        i = self._s.scalar(select(m.UserInvitation).where(
            m.UserInvitation.org_id == org_id,
            m.UserInvitation.email == email.strip().lower(),
            m.UserInvitation.status == "pending"))
        return _invitation(i) if i else None

    def create(self, *, org_id: uuid.UUID, email: str, grants: list,
               token_hash: str, expires_at: datetime,
               invited_by: Optional[uuid.UUID]) -> dto.Invitation:
        i = m.UserInvitation(org_id=org_id, email=email.strip().lower(),
                             grants=grants, token_hash=token_hash,
                             expires_at=expires_at, invited_by=invited_by)
        self._s.add(i)
        self._s.flush()
        return _invitation(i)

    def set_status(self, invitation_id: uuid.UUID, status: str) -> dto.Invitation:
        i = self._s.get(m.UserInvitation, invitation_id)
        if i is None:
            raise LookupError(f"invitation {invitation_id} not found")
        i.status = status
        self._s.flush()
        return _invitation(i)

    def rotate_token(self, invitation_id: uuid.UUID, *, token_hash: str,
                     expires_at: datetime) -> dto.Invitation:
        i = self._s.get(m.UserInvitation, invitation_id)
        if i is None:
            raise LookupError(f"invitation {invitation_id} not found")
        i.token_hash = token_hash
        i.expires_at = expires_at
        i.status = "pending"
        self._s.flush()
        return _invitation(i)


# ---------------------------------------------------------------------------
# Document (tenant-data — RLS already scopes these queries)
# ---------------------------------------------------------------------------
def _stale_extraction(idle_for: timedelta):
    """The one "this extraction job looks lost" rule: a not-discarded
    ``queued`` / ``processing`` document untouched for ``idle_for``. Shared by
    the stale sweep, the user re-queue and the inbox's ``stale`` flag.
    ``updated_at`` and now() are both the database's clock."""
    return and_(
        m.Document.status.in_(sorted(document_status.IN_EXTRACTION)),
        m.Document.discarded_at.is_(None),
        m.Document.updated_at <= func.now() - idle_for)


class SqlDocumentRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, document_id: uuid.UUID) -> Optional[dto.Document]:
        d = self._s.get(m.Document, document_id)
        return _document(d) if d else None

    def get_for_update(self,
                       document_id: uuid.UUID) -> Optional[dto.Document]:
        # FOR NO KEY UPDATE: blocks other writers of this row without blocking
        # inserts that only reference it.
        d = self._s.get(m.Document, document_id, populate_existing=True,
                        with_for_update={"key_share": True})
        return _document(d) if d else None

    def find_by_content_for_upload(self, company_id: uuid.UUID, *,
                                   content_sha256: str,
                                   kind: str) -> Optional[dto.Document]:
        # An advisory lock, because there may be no row to lock yet. The key
        # includes the company, so tenants never wait on each other.
        self._s.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(
            f"document-content:{company_id}:{content_sha256}", 0))))
        # a separate statement, so it sees what the previous lock holder committed
        d = self._s.scalar(
            select(m.Document)
            .where(m.Document.company_id == company_id,
                   m.Document.content_sha256 == content_sha256,
                   m.Document.kind == kind,
                   m.Document.discarded_at.is_(None),
                   m.Document.status != document_status.FAILED)
            .order_by(m.Document.created_at, m.Document.id)
            .limit(1))
        return _document(d) if d else None

    def find_by_invoice_for_extraction(
            self, company_id: uuid.UUID, *, party_gstin: str,
            invoice_number: str,
            exclude_id: uuid.UUID) -> Optional[dto.Document]:
        self._s.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(
            f"document-invoice:{company_id}:{party_gstin}:{invoice_number}",
            0))))
        # a separate statement, so it sees what the previous lock holder committed
        return self.find_by_invoice(
            company_id, party_gstin=party_gstin,
            invoice_number=invoice_number, exclude_id=exclude_id)

    def find_by_invoice(
            self, company_id: uuid.UUID, *, party_gstin: str,
            invoice_number: str,
            exclude_id: uuid.UUID) -> Optional[dto.Document]:
        d = self._s.scalar(
            select(m.Document)
            .where(m.Document.company_id == company_id,
                   m.Document.party_gstin == party_gstin,
                   m.Document.invoice_number == invoice_number,
                   m.Document.id != exclude_id,
                   m.Document.kind == "invoice",
                   m.Document.discarded_at.is_(None),
                   m.Document.status.not_in((document_status.QUEUED,
                                             document_status.PROCESSING,
                                             document_status.FAILED,
                                             document_status.REJECTED_DUPLICATE)))
            .order_by(m.Document.created_at, m.Document.id)
            .limit(1))
        return _document(d) if d else None

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.Document]:
        stmt = (select(m.Document)
                .where(m.Document.company_id == company_id,
                       m.Document.discarded_at.is_(None))
                .order_by(m.Document.created_at.desc()))
        return [_document(d) for d in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, filename: str,
               kind: str = "invoice", status: str = "uploaded",
               created_by: Optional[uuid.UUID] = None,
               extraction_json: Optional[dict] = None,
               storage_ref: Optional[str] = None,
               content_sha256: Optional[str] = None,
               byte_size: Optional[int] = None,
               content_type: Optional[str] = None) -> dto.Document:
        d = m.Document(org_id=org_id, company_id=company_id, filename=filename,
                       kind=kind, status=status, created_by=created_by,
                       extraction_json=extraction_json, storage_ref=storage_ref,
                       content_sha256=content_sha256, byte_size=byte_size,
                       content_type=content_type)
        self._s.add(d)
        self._s.flush()
        self._s.refresh(d)
        return _document(d)

    def set_storage_ref(self, document_id: uuid.UUID,
                        storage_ref: str) -> dto.Document:
        d = self._s.get(m.Document, document_id)
        if d is None:
            raise LookupError(f"document {document_id} not found")
        d.storage_ref = storage_ref
        self._s.flush()
        return _document(d)

    def update_extraction(self, document_id: uuid.UUID, *,
                          extraction_json: Optional[dict], status: str,
                          identity: Optional[Tuple[str, str]]
                          | EllipsisType = ...) -> dto.Document:
        d = self._s.get(m.Document, document_id)
        if d is None:
            raise LookupError(f"document {document_id} not found")
        d.extraction_json = extraction_json
        d.status = status
        if identity is not ...:
            d.party_gstin, d.invoice_number = identity or (None, None)
        self._s.flush()
        return _document(d)

    def transition_status(self, document_id: uuid.UUID, *, status: str,
                          allowed_from: Collection[str]) -> int:
        stmt = (update(m.Document)
                .where(m.Document.id == document_id,
                       m.Document.status.in_(sorted(allowed_from)))
                .values(status=status))
        return self._s.execute(stmt).rowcount

    def replace_original(self, document_id: uuid.UUID, *, expected_ref: str,
                         new_ref: str, content_type: str,
                         byte_size: int) -> int:
        # updated_at is named so the column's onupdate does not fire.
        stmt = (update(m.Document)
                .where(m.Document.id == document_id,
                       m.Document.storage_ref == expected_ref)
                .values(storage_ref=new_ref, content_type=content_type,
                        byte_size=byte_size, updated_at=m.Document.updated_at)
                .execution_options(synchronize_session="fetch"))
        return self._s.execute(stmt).rowcount

    def discard(self, document_id: uuid.UUID, *,
                refused_from: Collection[str]) -> int:
        stmt = (update(m.Document)
                .where(m.Document.id == document_id,
                       m.Document.discarded_at.is_(None),
                       m.Document.status.not_in(sorted(refused_from)))
                .values(discarded_at=func.now()))
        return self._s.execute(stmt).rowcount

    def requeue(self, document_id: uuid.UUID, *,
                allowed_from: Collection[str],
                stale_after: Optional[timedelta] = None) -> int:
        allowed = m.Document.status.in_(sorted(allowed_from))
        # The stale rule is part of the WHERE, so a job that settles or a
        # claim that lands meanwhile is never overtaken.
        which = allowed if stale_after is None else or_(
            allowed, _stale_extraction(stale_after))
        stmt = (update(m.Document)
                .where(m.Document.id == document_id,
                       m.Document.discarded_at.is_(None), which)
                .values(status=document_status.QUEUED,
                        # A stale claim keeps its number, so the abandoned
                        # attempt can never settle over the new one.
                        extraction_attempts=case(
                            (allowed, 0),
                            else_=m.Document.extraction_attempts),
                        extraction_json=null(), party_gstin=None,
                        invoice_number=None))
        return self._s.execute(stmt).rowcount

    def extraction_wait(self, document_ids: Collection[uuid.UUID], *,
                        stale_after: timedelta) -> Dict[uuid.UUID, int]:
        if not document_ids:
            return {}
        left = func.extract(
            "epoch", m.Document.updated_at + stale_after - func.now())
        stmt = (select(m.Document.id,
                       case((_stale_extraction(stale_after), 0),
                            else_=func.greatest(func.ceil(left), 1)))
                .where(m.Document.id.in_(list(document_ids)),
                       m.Document.status.in_(
                           sorted(document_status.IN_EXTRACTION)),
                       m.Document.discarded_at.is_(None)))
        return {i: int(s) for i, s in self._s.execute(stmt)}

    def claim_extraction(self, document_id: uuid.UUID, *,
                         company_id: uuid.UUID) -> Optional[int]:
        return self._s.execute(
            update(m.Document)
            .where(m.Document.id == document_id,
                   m.Document.company_id == company_id,
                   m.Document.status == document_status.QUEUED,
                   m.Document.discarded_at.is_(None))
            .values(status=document_status.PROCESSING,
                    extraction_attempts=m.Document.extraction_attempts + 1)
            .returning(m.Document.extraction_attempts)).scalar_one_or_none()

    def settle_extraction(self, document_id: uuid.UUID, *, attempt: int,
                          status: str,
                          extraction_json: Optional[dict] = None,
                          identity: Optional[Tuple[str, str]] = None) -> bool:
        values = {"status": status}
        if extraction_json is not None:
            values["extraction_json"] = extraction_json
            # the identity describes the reading, so they change together
            values["party_gstin"], values["invoice_number"] = (
                identity or (None, None))
        stmt = (update(m.Document)
                .where(m.Document.id == document_id,
                       m.Document.status == document_status.PROCESSING,
                       m.Document.extraction_attempts == attempt,
                       # discarded mid-read: the result is dropped
                       m.Document.discarded_at.is_(None))
                .values(**values))
        return self._s.execute(stmt).rowcount == 1

    def lock_stale_extractions(self, company_id: uuid.UUID, *,
                               idle_for: timedelta) -> List[dto.Document]:
        stmt = (select(m.Document)
                .where(m.Document.company_id == company_id,
                       _stale_extraction(idle_for))
                .order_by(m.Document.created_at, m.Document.id)
                .with_for_update(skip_locked=True, key_share=True))
        return [_document(d) for d in self._s.scalars(stmt)]

    def storage_usage(self, company_id: uuid.UUID) -> Tuple[int, int]:
        used, count = self._s.execute(
            select(func.coalesce(func.sum(m.Document.byte_size), 0),
                   func.count())
            .where(m.Document.company_id == company_id,
                   m.Document.storage_ref.is_not(None),
                   m.Document.original_deleted_at.is_(None))).one()
        return int(used), count

    def lock_storage(self, company_id: uuid.UUID) -> None:
        self._s.execute(select(func.pg_advisory_xact_lock(
            func.hashtextextended(f"storage:{company_id}", 0))))

    def list_jobs(self, company_id: uuid.UUID, *, stuck: bool, failed: bool,
                  stale_after: timedelta, limit: int
                  ) -> List[Tuple[dto.Document, datetime, int]]:
        wanted = []
        if stuck:
            wanted.append(_stale_extraction(stale_after))
        if failed:
            wanted.append(and_(m.Document.status == document_status.FAILED,
                               m.Document.discarded_at.is_(None)))
        if not wanted:
            return []
        idle = func.floor(func.extract(
            "epoch", func.now() - m.Document.updated_at))
        stmt = (select(m.Document, m.Document.updated_at, idle)
                .where(m.Document.company_id == company_id, or_(*wanted))
                .order_by(m.Document.updated_at, m.Document.id).limit(limit))
        return [(_document(d), updated_at, int(seconds))
                for d, updated_at, seconds in self._s.execute(stmt)]

    def reset_extraction(self, document_id: uuid.UUID, *, status: str,
                         extraction_json: Optional[dict] = None) -> None:
        values = {"status": status, "updated_at": func.now()}
        if extraction_json is not None:
            values["extraction_json"] = extraction_json
        self._s.execute(update(m.Document)
                        .where(m.Document.id == document_id).values(**values))


# ---------------------------------------------------------------------------
# Accounting engine masters-lite (Phase C0) — tenant-data, RLS already scopes
# every query to the active company. Create methods wrap the INSERT in a
# SAVEPOINT (begin_nested) so a unique-constraint clash rolls back only that
# INSERT and maps to a typed Duplicate* error, leaving the request txn usable
# (mirrors SqlCompanyRepo).
# ---------------------------------------------------------------------------
class SqlFinancialYearRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, fy_id: uuid.UUID) -> Optional[dto.FinancialYear]:
        f = self._s.get(m.FinancialYear, fy_id)
        return _financial_year(f) if f else None

    def find_by_label(self, company_id: uuid.UUID,
                      label: str) -> Optional[dto.FinancialYear]:
        f = self._s.scalar(select(m.FinancialYear).where(
            m.FinancialYear.company_id == company_id,
            m.FinancialYear.label == label))
        return _financial_year(f) if f else None

    def find_for_date(self, company_id: uuid.UUID,
                      on: date) -> List[dto.FinancialYear]:
        stmt = (select(m.FinancialYear)
                .where(m.FinancialYear.company_id == company_id,
                       m.FinancialYear.start_date <= on,
                       m.FinancialYear.end_date >= on)
                .order_by(m.FinancialYear.start_date))
        return [_financial_year(f) for f in self._s.scalars(stmt)]

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.FinancialYear]:
        stmt = (select(m.FinancialYear)
                .where(m.FinancialYear.company_id == company_id)
                .order_by(m.FinancialYear.start_date))
        return [_financial_year(f) for f in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               start_date: date, end_date: date, label: str,
               status: str = "open") -> dto.FinancialYear:
        f = m.FinancialYear(org_id=org_id, company_id=company_id,
                            start_date=start_date, end_date=end_date,
                            label=label, status=status)
        self._s.add(f)
        self._s.flush()
        self._s.refresh(f)
        return _financial_year(f)

    def lock(self, fy_id: uuid.UUID) -> None:
        """Row-lock the FY until the transaction ends (serialises opening
        re-posts, plan 0012 S6)."""
        self._s.execute(select(m.FinancialYear.id)
                        .where(m.FinancialYear.id == fy_id).with_for_update())

    def set_status(self, fy_id: uuid.UUID, status: str) -> dto.FinancialYear:
        f = self._s.get(m.FinancialYear, fy_id)
        if f is None:
            raise LookupError(f"financial year {fy_id} not found")
        f.status = status
        self._s.flush()
        return _financial_year(f)


class SqlFinancialPeriodRepo:
    """Monthly financial periods (Phase C3, ADR-0025 #6). Tenant-data — RLS
    scopes every query. ``ensure`` find-or-creates (open) under a SAVEPOINT (the
    (fy, month) UNIQUE is the backstop for a concurrent inserter), mirroring the
    numbering repo."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, period_id: uuid.UUID) -> Optional[dto.FinancialPeriod]:
        p = self._s.get(m.FinancialPeriod, period_id)
        return _financial_period(p) if p else None

    def find(self, fy_id: uuid.UUID,
             month: int) -> Optional[dto.FinancialPeriod]:
        p = self._s.scalar(select(m.FinancialPeriod).where(
            m.FinancialPeriod.fy_id == fy_id,
            m.FinancialPeriod.month == month))
        return _financial_period(p) if p else None

    def list_for_fy(self, fy_id: uuid.UUID) -> List[dto.FinancialPeriod]:
        stmt = (select(m.FinancialPeriod)
                .where(m.FinancialPeriod.fy_id == fy_id)
                .order_by(m.FinancialPeriod.month))
        return [_financial_period(p) for p in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               fy_id: uuid.UUID, month: int,
               status: str = "open") -> dto.FinancialPeriod:
        p = m.FinancialPeriod(org_id=org_id, company_id=company_id, fy_id=fy_id,
                              month=month, status=status)
        self._s.add(p)
        self._s.flush()
        self._s.refresh(p)
        return _financial_period(p)

    def ensure(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               fy_id: uuid.UUID, month: int) -> dto.FinancialPeriod:
        existing = self.find(fy_id, month)
        if existing is not None:
            return existing
        try:
            with self._s.begin_nested():
                p = m.FinancialPeriod(org_id=org_id, company_id=company_id,
                                      fy_id=fy_id, month=month, status="open")
                self._s.add(p)
                self._s.flush()
                self._s.refresh(p)
                return _financial_period(p)
        except IntegrityError:
            # A concurrent inserter won the (fy, month) UNIQUE — re-read it.
            existing = self.find(fy_id, month)
            assert existing is not None
            return existing

    def set_status(self, period_id: uuid.UUID, *, status: str,
                   locked_by: Optional[uuid.UUID] = None,
                   locked_at: Optional[datetime] = None
                   ) -> dto.FinancialPeriod:
        p = self._s.get(m.FinancialPeriod, period_id)
        if p is None:
            raise LookupError(f"financial period {period_id} not found")
        p.status = status
        # Record who/when on lock; clear the stamps on unlock.
        p.locked_by = locked_by if status == "locked" else None
        p.locked_at = locked_at if status == "locked" else None
        self._s.flush()
        return _financial_period(p)


class SqlAccountGroupRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, group_id: uuid.UUID) -> Optional[dto.AccountGroup]:
        g = self._s.get(m.AccountGroup, group_id)
        return _account_group(g) if g else None

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[dto.AccountGroup]:
        g = self._s.scalar(select(m.AccountGroup).where(
            m.AccountGroup.company_id == company_id,
            m.AccountGroup.name == name))
        return _account_group(g) if g else None

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.AccountGroup]:
        stmt = (select(m.AccountGroup)
                .where(m.AccountGroup.company_id == company_id)
                .order_by(m.AccountGroup.name))
        return [_account_group(g) for g in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               nature: str, parent_id: Optional[uuid.UUID] = None,
               is_system: bool = False) -> dto.AccountGroup:
        g = m.AccountGroup(org_id=org_id, company_id=company_id, name=name,
                          nature=nature, parent_id=parent_id,
                          is_system=is_system)
        try:
            with self._s.begin_nested():
                self._s.add(g)
                self._s.flush()
        except IntegrityError as exc:
            if _violated(exc) == "uq_account_groups_company_name":
                raise DuplicateAccountGroupName(name) from exc
            raise
        self._s.refresh(g)
        return _account_group(g)

    def lock_company(self, company_id: uuid.UUID) -> None:
        # FOR NO KEY UPDATE: doesn't block rows that merely reference the company
        self._s.execute(select(m.Company.id).where(m.Company.id == company_id)
                        .with_for_update(key_share=True))

    def update(self, group_id: uuid.UUID, *, name: Optional[str] = None,
               parent_id: Optional[uuid.UUID] = None) -> dto.AccountGroup:
        g = self._s.get(m.AccountGroup, group_id)
        if g is None:
            raise LookupError(f"account group {group_id} not found")
        try:
            with self._s.begin_nested():
                if name is not None:
                    g.name = name
                if parent_id is not None:
                    g.parent_id = parent_id
                self._s.flush()
        except IntegrityError as exc:
            if _violated(exc) == "uq_account_groups_company_name":
                raise DuplicateAccountGroupName(name or "") from exc
            raise
        return _account_group(g)

    def set_nature(self, group_ids: Collection[uuid.UUID],
                   nature: str) -> None:
        for g in self._s.scalars(select(m.AccountGroup).where(
                m.AccountGroup.id.in_(list(group_ids)))):
            g.nature = nature
        self._s.flush()

    def delete(self, group_id: uuid.UUID) -> None:
        g = self._s.get(m.AccountGroup, group_id)
        if g is None:
            return
        try:
            with self._s.begin_nested():
                self._s.delete(g)
                self._s.flush()
        except IntegrityError as exc:      # the RESTRICT foreign keys
            raise AccountGroupInUse(str(group_id)) from exc


def _party_clash(exc: IntegrityError, *, name: str,
                 gstin: Optional[str]) -> ValueError:
    if _violated(exc) == "uq_parties_company_gstin":
        return DuplicatePartyGstin(
            f"A party with GSTIN {gstin} already exists in this company.")
    return DuplicatePartyName(
        f"A party named {name!r} already exists in this company.")


class SqlPartyRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, party_id: uuid.UUID) -> Optional[dto.Party]:
        p = self._s.get(m.Party, party_id)
        return _party(p) if p else None

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[dto.Party]:
        # case-insensitive; served by uq_parties_company_lower_name
        p = self._s.scalar(select(m.Party).where(
            m.Party.company_id == company_id,
            func.lower(m.Party.name) == func.lower(name)))
        return _party(p) if p else None

    def find_by_gstin(self, company_id: uuid.UUID,
                      gstin: str) -> Optional[dto.Party]:
        if not gstin:
            return None
        p = self._s.scalar(select(m.Party).where(
            m.Party.company_id == company_id, m.Party.gstin == gstin))
        return _party(p) if p else None

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.Party]:
        stmt = (select(m.Party).where(m.Party.company_id == company_id)
                .order_by(m.Party.name))
        return [_party(p) for p in self._s.scalars(stmt)]

    def existing_names(self, company_id: uuid.UUID,
                       names: Collection[str]) -> set[str]:
        if not names:
            return set()
        # case-insensitive, like the bridge's name match (plan 0011)
        found = {n.lower() for n in self._s.scalars(select(m.Party.name).where(
            m.Party.company_id == company_id,
            func.lower(m.Party.name).in_(sorted({n.lower() for n in names}))))}
        return {n for n in names if n.lower() in found}

    def existing_gstins(self, company_id: uuid.UUID,
                        gstins: Collection[str]) -> set[str]:
        if not gstins:
            return set()
        return set(self._s.scalars(select(m.Party.gstin).where(
            m.Party.company_id == company_id,
            m.Party.gstin.in_(sorted(set(gstins))))))

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               party_type: str = "both", gstin: Optional[str] = None,
               state_code: str = "", pan: Optional[str] = None,
               address: Optional[str] = None, pincode: Optional[str] = None,
               registration_type: str = "Regular",
               reverse_charge_default: bool = False) -> dto.Party:
        p = m.Party(org_id=org_id, company_id=company_id, name=name,
                    party_type=party_type, gstin=gstin, state_code=state_code,
                    pan=pan, address=address, pincode=pincode,
                    registration_type=registration_type,
                    reverse_charge_default=reverse_charge_default)
        try:
            with self._s.begin_nested():
                self._s.add(p)
                self._s.flush()
        except IntegrityError as exc:
            raise _party_clash(exc, name=name, gstin=gstin) from exc
        self._s.refresh(p)
        return _party(p)


    _PARTY_COLUMNS = ("name", "gstin", "state_code", "pan", "address",
                      "pincode", "registration_type", "reverse_charge_default")

    def update(self, party_id: uuid.UUID, changes: dict) -> dto.Party:
        p = self._s.get(m.Party, party_id)
        if p is None:
            raise LookupError(f"party {party_id} not found")
        for key, value in changes.items():
            if key not in self._PARTY_COLUMNS:
                raise ValueError(f"party column {key!r} is not editable")
            setattr(p, key, value)
        try:
            with self._s.begin_nested():
                self._s.flush()
        except IntegrityError as exc:
            self._s.refresh(p)
            raise _party_clash(exc, name=changes.get("name", p.name),
                               gstin=changes.get("gstin")) from exc
        self._s.refresh(p)
        return _party(p)

    def lock(self, party_id: uuid.UUID) -> None:
        self._s.execute(select(m.Party.id).where(m.Party.id == party_id)
                        .with_for_update())

    def delete(self, party_id: uuid.UUID) -> bool:
        p = self._s.get(m.Party, party_id)
        if p is None:
            return False
        self._s.delete(p)
        self._s.flush()
        return True


class SqlLedgerRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, ledger_id: uuid.UUID) -> Optional[dto.Ledger]:
        x = self._s.get(m.Ledger, ledger_id)
        return _ledger(x) if x else None

    def lock(self, ledger_id: uuid.UUID) -> None:
        """Row-lock the ledger until the transaction ends (serialises the cash
        balance check of concurrent posts against one ledger, plan 0010 K10)."""
        self._s.execute(select(m.Ledger.id).where(m.Ledger.id == ledger_id)
                        .with_for_update())

    def find_by_name(self, company_id: uuid.UUID,
                     name: str) -> Optional[dto.Ledger]:
        # case-insensitive; served by uq_ledgers_company_lower_name
        x = self._s.scalar(select(m.Ledger).where(
            m.Ledger.company_id == company_id,
            func.lower(m.Ledger.name) == func.lower(name)))
        return _ledger(x) if x else None

    def find_by_party(self, party_id: uuid.UUID) -> Optional[dto.Ledger]:
        x = self._s.scalar(select(m.Ledger).where(m.Ledger.party_id == party_id))
        return _ledger(x) if x else None

    def update(self, ledger_id: uuid.UUID, *, name: Optional[str] = None,
               account_group_id: Optional[uuid.UUID] = None) -> dto.Ledger:
        x = self._s.get(m.Ledger, ledger_id)
        if x is None:
            raise LookupError(f"ledger {ledger_id} not found")
        if name is not None:
            x.name = name
        if account_group_id is not None:
            x.account_group_id = account_group_id
        try:
            with self._s.begin_nested():
                self._s.flush()
        except IntegrityError as exc:
            self._s.refresh(x)
            raise DuplicateLedgerName(
                f"A ledger named {name!r} already exists in this company.") from exc
        self._s.refresh(x)
        return _ledger(x)

    def delete(self, ledger_id: uuid.UUID) -> bool:
        x = self._s.get(m.Ledger, ledger_id)
        if x is None:
            return False
        try:
            with self._s.begin_nested():
                self._s.delete(x)
                self._s.flush()
        except IntegrityError as exc:
            raise LedgerInUse(f"ledger {ledger_id} is referenced") from exc
        return True

    def usage(self, company_id: uuid.UUID, *,
              ledger_ids: Optional[Collection[uuid.UUID]] = None
              ) -> Dict[uuid.UUID, LedgerUsage]:
        has_entries = (select(m.LedgerEntry.id)
                       .where(m.LedgerEntry.ledger_id == m.Ledger.id)
                       .exists())
        has_lines = (select(m.VoucherLine.id)
                     .where(m.VoucherLine.ledger_id == m.Ledger.id).exists())
        stmt = (select(m.Ledger.id, has_entries, has_lines)
                .where(m.Ledger.company_id == company_id))
        if ledger_ids is not None:
            stmt = stmt.where(m.Ledger.id.in_(list(ledger_ids)))
        return {lid: LedgerUsage(has_entries=bool(e), has_lines=bool(ln))
                for lid, e, ln in self._s.execute(stmt)}

    def find_by_code(self, company_id: uuid.UUID,
                     code: str) -> Optional[dto.Ledger]:
        x = self._s.scalar(select(m.Ledger).where(
            m.Ledger.company_id == company_id, m.Ledger.code == code))
        return _ledger(x) if x else None

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.Ledger]:
        stmt = (select(m.Ledger).where(m.Ledger.company_id == company_id)
                .order_by(m.Ledger.name))
        return [_ledger(x) for x in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               account_group_id: uuid.UUID, name: str,
               code: Optional[str] = None, is_system: bool = False,
               party_id: Optional[uuid.UUID] = None) -> dto.Ledger:
        x = m.Ledger(org_id=org_id, company_id=company_id,
                     account_group_id=account_group_id, name=name, code=code,
                     is_system=is_system, party_id=party_id)
        try:
            with self._s.begin_nested():
                self._s.add(x)
                self._s.flush()
        except IntegrityError as exc:
            raise DuplicateLedgerName(
                f"A ledger named {name!r} already exists in this company.") from exc
        self._s.refresh(x)
        return _ledger(x)


class SqlVoucherTypeRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, voucher_type_id: uuid.UUID) -> Optional[dto.VoucherType]:
        v = self._s.get(m.VoucherType, voucher_type_id)
        return _voucher_type(v) if v else None

    def find_by_code(self, company_id: uuid.UUID,
                     code: str) -> Optional[dto.VoucherType]:
        v = self._s.scalar(select(m.VoucherType).where(
            m.VoucherType.company_id == company_id, m.VoucherType.code == code))
        return _voucher_type(v) if v else None

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.VoucherType]:
        stmt = (select(m.VoucherType)
                .where(m.VoucherType.company_id == company_id)
                .order_by(m.VoucherType.name))
        return [_voucher_type(v) for v in self._s.scalars(stmt)]

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               code: str, nature: str, number_prefix: str = "",
               number_width: int = 4,
               is_system: bool = False) -> dto.VoucherType:
        v = m.VoucherType(org_id=org_id, company_id=company_id, name=name,
                          code=code, nature=nature, number_prefix=number_prefix,
                          number_width=number_width, is_system=is_system)
        self._s.add(v)
        self._s.flush()
        self._s.refresh(v)
        return _voucher_type(v)


# ---------------------------------------------------------------------------
# Voucher + draft lines (Phase C1) — the mutable draft tier (ADR-0020). Create
# writes a `draft` (number NULL) and its lines in one flush; it never touches
# `ledger_entries` (that tier is C2). The extraction idempotency-key clash is
# caught in a SAVEPOINT and mapped to DuplicateVoucherSource (mirrors the other
# create methods). Line order defines `line_no` (1-based).
# ---------------------------------------------------------------------------
def _norm_sql(col):
    """SQL twin of ``gst_detail.normalise_invoice_no``."""
    return func.upper(func.regexp_replace(col, r"[/\-\s.]", "", "g"))


def _invoice_no_matches(raw: str):
    """Rows whose shown invoice no. contains ``raw`` (normalised, literal)."""
    needle = gst_detail.normalise_invoice_no(raw)
    escaped = (needle.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    pat = f"%{escaped}%"
    shown = case(
        (m.Voucher.voucher_type.has(m.VoucherType.nature == "purchase"),
         m.Voucher.party_invoice_no),
        (m.Voucher.voucher_type.has(m.VoucherType.nature == "credit_note"),
         m.Voucher.number),
        (m.Voucher.voucher_type.has(m.VoucherType.nature == "debit_note"),
         func.coalesce(m.Voucher.party_invoice_no, m.Voucher.number)),
        else_=func.coalesce(m.Voucher.external_invoice_no, m.Voucher.number))
    return _norm_sql(shown).like(pat, escape="\\")


class SqlVoucherRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _orm_lines(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                   lines: List[DraftLineInput]) -> List[m.VoucherLine]:
        return [
            m.VoucherLine(
                org_id=org_id, company_id=company_id, line_no=i,
                ledger_id=ln.ledger_id, debit=ln.debit, credit=ln.credit,
                narration=ln.narration, bill_ref=ln.bill_ref,
                bill_type=ln.bill_type, cost_centre_id=ln.cost_centre_id)
            for i, ln in enumerate(lines, start=1)]

    def get(self, voucher_id: uuid.UUID) -> Optional[dto.Voucher]:
        v = self._s.get(m.Voucher, voucher_id)
        return _voucher(v) if v else None

    def find_by_source_document(
            self, *, company_id: uuid.UUID, source: str,
            source_document_id: uuid.UUID, source_item_key: int,
            voucher_type_id: uuid.UUID) -> Optional[dto.Voucher]:
        v = self._s.scalar(select(m.Voucher).where(
            m.Voucher.company_id == company_id, m.Voucher.source == source,
            m.Voucher.source_document_id == source_document_id,
            m.Voucher.source_item_key == source_item_key,
            m.Voucher.voucher_type_id == voucher_type_id))
        return _voucher(v) if v else None

    def list_for_source_document(
            self, *, company_id: uuid.UUID,
            source_document_id: uuid.UUID) -> List[dto.Voucher]:
        stmt = (select(m.Voucher)
                .where(m.Voucher.company_id == company_id,
                       m.Voucher.source_document_id == source_document_id)
                .order_by(m.Voucher.source_item_key, m.Voucher.created_at,
                          m.Voucher.id))
        return [_voucher(v) for v in self._s.scalars(stmt)]

    def list_for_source_documents(
            self, *, company_id: uuid.UUID,
            source_document_ids: Collection[uuid.UUID]) -> List[dto.Voucher]:
        stmt = (select(m.Voucher)
                .options(selectinload(m.Voucher.lines))
                .where(m.Voucher.company_id == company_id,
                       m.Voucher.source_document_id.in_(source_document_ids))
                .order_by(m.Voucher.source_item_key, m.Voucher.created_at,
                          m.Voucher.id))
        return [_voucher(v) for v in self._s.scalars(stmt)]

    def list_for_company(self, company_id: uuid.UUID,
                         status: Optional[str] = None,
                         invoice_no: Optional[str] = None
                         ) -> List[dto.Voucher]:
        stmt = select(m.Voucher).where(m.Voucher.company_id == company_id)
        if status is not None:
            stmt = stmt.where(m.Voucher.status == status)
        if invoice_no is not None and invoice_no.strip():
            stmt = stmt.where(_invoice_no_matches(invoice_no))
        stmt = stmt.order_by(m.Voucher.created_at)
        return [_voucher(v) for v in self._s.scalars(stmt)]

    def set_gst_detail(self, voucher_id: uuid.UUID, gst: GstDetailInput, *,
                       replace_lines: bool = False) -> dto.Voucher:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            raise LookupError(f"voucher {voucher_id} not found")
        v.party_invoice_no = gst.party_invoice_no
        v.party_invoice_date = gst.party_invoice_date
        v.external_invoice_no = gst.external_invoice_no
        v.place_of_supply = gst.place_of_supply
        v.party_gstin = gst.party_gstin
        v.gst_detail_status = gst.gst_detail_status
        if gst.reverse_charge is not None:
            v.reverse_charge = gst.reverse_charge
        if replace_lines:
            for ln in list(v.gst_lines):
                self._s.delete(ln)
            self._s.flush()
            v.gst_lines = self._orm_gst_lines(
                org_id=v.org_id, company_id=v.company_id,
                lines=gst.lines or [])
        self._s.flush()
        self._s.refresh(v)
        return _voucher(v)

    @staticmethod
    def _orm_gst_lines(*, org_id: uuid.UUID, company_id: uuid.UUID,
                       lines) -> List[m.VoucherGstLine]:
        return [m.VoucherGstLine(
            org_id=org_id, company_id=company_id, line_no=i,
            hsn_sac=x.hsn_sac, gst_rate=x.gst_rate,
            taxable_value=x.taxable_value, igst=x.igst, cgst=x.cgst,
            sgst=x.sgst, cess=x.cess, qty=x.qty, uqc=x.uqc)
            for i, x in enumerate(lines, start=1)]

    def find_posted_purchase_by_invoice(
            self, *, company_id: uuid.UUID, fy_id: uuid.UUID, party_gstin: str,
            invoice_no_normalised: str,
            exclude_id: Optional[uuid.UUID] = None
            ) -> Optional[dto.Voucher]:
        v, vt = m.Voucher, m.VoucherType
        stmt = (select(v).join(vt, vt.id == v.voucher_type_id)
                .where(v.company_id == company_id, v.fy_id == fy_id,
                       vt.nature == "purchase", v.status == "posted",
                       v.reversal_voucher_id.is_(None),
                       v.party_gstin == party_gstin,
                       _norm_sql(v.party_invoice_no) == invoice_no_normalised)
                .order_by(v.posted_at, v.id).limit(1))
        if exclude_id is not None:
            stmt = stmt.where(v.id != exclude_id)
        found = self._s.scalar(stmt)
        return _voucher(found) if found else None

    def notes_against(self, voucher_id: uuid.UUID) -> List[dto.Voucher]:
        stmt = (select(m.Voucher)
                .where(m.Voucher.against_voucher_id == voucher_id)
                .order_by(m.Voucher.date, m.Voucher.created_at, m.Voucher.id))
        return [_voucher(v) for v in self._s.scalars(stmt)]

    def list_gst_period(self, company_id: uuid.UUID, *, date_from: date,
                        date_to: date,
                        natures: Collection[str]) -> List[dto.Voucher]:
        """Plan 0018 C3: the period's vouchers of the GST natures in one
        statement per table (lines / GST lines / items / originals batched)."""
        vt = m.VoucherType
        stmt = (select(m.Voucher)
                .join(vt, vt.id == m.Voucher.voucher_type_id)
                .where(m.Voucher.company_id == company_id,
                       m.Voucher.date >= date_from, m.Voucher.date <= date_to,
                       m.Voucher.status != "draft",
                       vt.nature.in_(list(natures)))
                .options(selectinload(m.Voucher.lines),
                         selectinload(m.Voucher.against_voucher))
                .order_by(m.Voucher.date, m.Voucher.number, m.Voucher.id))
        return [_voucher(v) for v in self._s.scalars(stmt)]

    def get_many(self, voucher_ids: Collection[uuid.UUID]
                 ) -> Dict[uuid.UUID, dto.Voucher]:
        ids = list(set(voucher_ids))
        if not ids:
            return {}
        stmt = (select(m.Voucher).where(m.Voucher.id.in_(ids))
                .options(selectinload(m.Voucher.lines),
                         selectinload(m.Voucher.against_voucher)))
        return {v.id: _voucher(v) for v in self._s.scalars(stmt)}

    def lock_row(self, voucher_id: uuid.UUID) -> Optional[dto.Voucher]:
        v = self._s.scalar(select(m.Voucher)
                           .where(m.Voucher.id == voucher_id)
                           .with_for_update()
                           .execution_options(populate_existing=True))
        return _voucher(v) if v else None

    def has_posted(self, company_id: uuid.UUID) -> bool:
        """True once any voucher of the company has been posted (a cancelled
        voucher was posted too — it keeps its number)."""
        stmt = (select(m.Voucher.id)
                .where(m.Voucher.company_id == company_id,
                       m.Voucher.status.in_(("posted", "cancelled")))
                .limit(1))
        return self._s.scalar(stmt) is not None

    def create_draft(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                     fy_id: uuid.UUID, voucher_type_id: uuid.UUID,
                     date: date, lines: List[DraftLineInput],
                     narration: Optional[str] = None, source: str = "manual",
                     source_document_id: Optional[uuid.UUID] = None,
                     source_item_key: Optional[int] = None,
                     created_by: Optional[uuid.UUID] = None,
                     items: Optional[List[ItemLineInput]] = None,
                     gst: Optional[GstDetailInput] = None
                     ) -> dto.Voucher:
        v = m.Voucher(
            org_id=org_id, company_id=company_id, fy_id=fy_id,
            voucher_type_id=voucher_type_id, number=None, date=date,
            status="draft", narration=narration, source=source,
            source_document_id=source_document_id,
            source_item_key=source_item_key, created_by=created_by,
            lines=self._orm_lines(org_id=org_id, company_id=company_id,
                                  lines=lines),
            items=[m.VoucherItemLine(
                org_id=org_id, company_id=company_id, line_no=i,
                stock_item_id=x.stock_item_id, qty=x.qty, unit=x.unit,
                rate=x.rate, value=x.value, gst_rate=x.gst_rate,
                cess_rate=x.cess_rate, is_contra=x.is_contra,
                offsets_item_line_id=x.offsets_item_line_id)
                for i, x in enumerate(items or [], start=1)])
        if gst is not None:
            v.party_invoice_no = gst.party_invoice_no
            v.party_invoice_date = gst.party_invoice_date
            v.external_invoice_no = gst.external_invoice_no
            v.place_of_supply = gst.place_of_supply
            v.party_gstin = gst.party_gstin
            v.gst_detail_status = gst.gst_detail_status
            v.gst_lines = self._orm_gst_lines(
                org_id=org_id, company_id=company_id, lines=gst.lines or [])
            v.against_voucher_id = gst.against_voucher_id
            v.original_invoice_no = gst.original_invoice_no
            v.original_invoice_date = gst.original_invoice_date
            v.note_reason = gst.note_reason
            v.reverse_charge = bool(gst.reverse_charge)
        try:
            with self._s.begin_nested():
                self._s.add(v)
                self._s.flush()
        except IntegrityError as exc:
            if _violated(exc).startswith("fk_voucher_item_lines"):
                raise
            raise DuplicateVoucherSource(
                "A draft already exists for this source document and voucher "
                "type in this company.") from exc
        self._s.refresh(v)
        return _voucher(v)

    def replace_lines(self, voucher_id: uuid.UUID,
                      lines: List[DraftLineInput]) -> dto.Voucher:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            raise LookupError(f"voucher {voucher_id} not found")
        # Delete the current lines and flush FIRST, so the re-numbered new lines
        # (line_no 1..n) cannot collide with old ones on the (voucher_id,
        # line_no) unique key within a single flush (INSERTs would otherwise run
        # before the orphan DELETEs).
        for ln in list(v.lines):
            self._s.delete(ln)
        self._s.flush()
        v.lines = self._orm_lines(org_id=v.org_id, company_id=v.company_id,
                                  lines=lines)
        self._s.flush()
        self._s.refresh(v)
        return _voucher(v)

    def update_header(self, voucher_id: uuid.UUID, *,
                      date: Optional[date] = None,
                      narration: Optional[str] = None) -> dto.Voucher:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            raise LookupError(f"voucher {voucher_id} not found")
        if date is not None:
            v.date = date
        if narration is not None:
            v.narration = narration
        self._s.flush()
        return _voucher(v)

    def delete(self, voucher_id: uuid.UUID) -> bool:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            return False
        self._s.delete(v)
        self._s.flush()
        return True

    def mark_posted(self, voucher_id: uuid.UUID, *,
                    posted_by: Optional[uuid.UUID],
                    posted_at: datetime) -> int:
        # The guarded, atomic draft→posted transition (ADR-0025 #4). A single
        # conditional UPDATE: the DB re-evaluates ``status='draft'`` while
        # holding the row lock, so two concurrent posts of the same voucher can
        # never both match — the first flips it to 'posted', the second sees 0
        # rows. ``synchronize_session='fetch'`` keeps any in-session Voucher
        # object consistent with the new status.
        result = self._s.execute(
            update(m.Voucher)
            .where(m.Voucher.id == voucher_id, m.Voucher.status == "draft")
            .values(status="posted", posted_by=posted_by, posted_at=posted_at)
            .execution_options(synchronize_session="fetch"))
        self._s.flush()
        return result.rowcount

    def set_number(self, voucher_id: uuid.UUID, number: str) -> None:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            raise LookupError(f"voucher {voucher_id} not found")
        v.number = number
        self._s.flush()

    def mark_cancelled(self, voucher_id: uuid.UUID, *,
                       cancelled_by_voucher_id: uuid.UUID) -> int:
        # Guarded posted→cancelled transition (ADR-0025 #5). Conditional on
        # status='posted' so only a live posted voucher is ever cancelled, and
        # on there being no reversal so one is never unwound twice; the number
        # is left untouched (retained + flagged, not reused).
        result = self._s.execute(
            update(m.Voucher)
            .where(m.Voucher.id == voucher_id, m.Voucher.status == "posted",
                   m.Voucher.reversal_voucher_id.is_(None))
            .values(status="cancelled",
                    cancelled_by_voucher_id=cancelled_by_voucher_id)
            .execution_options(synchronize_session="fetch"))
        self._s.flush()
        return result.rowcount

    def set_reverses_link(self, voucher_id: uuid.UUID,
                          reverses_voucher_id: uuid.UUID) -> None:
        v = self._s.get(m.Voucher, voucher_id)
        if v is None:
            raise LookupError(f"voucher {voucher_id} not found")
        v.reverses_voucher_id = reverses_voucher_id
        self._s.flush()

    def claim_reversal(self, voucher_id: uuid.UUID, *,
                       reversal_voucher_id: uuid.UUID) -> bool:
        # Guarded claim of the original's one reversal slot (ADR-0025 #5). The
        # row lock makes a concurrent claimant wait, then re-check the WHERE
        # against the committed row, so it matches nothing.
        claimed = self._s.execute(
            update(m.Voucher)
            .where(m.Voucher.id == voucher_id, m.Voucher.status == "posted",
                   m.Voucher.reversal_voucher_id.is_(None))
            .values(reversal_voucher_id=reversal_voucher_id)
            .returning(m.Voucher.id)
            .execution_options(synchronize_session="fetch")).first()
        self._s.flush()
        return claimed is not None


# ---------------------------------------------------------------------------
# Gapless voucher numbering (Phase C2.2, ADR-0025 #3). The series counter row is
# SELECT … FOR UPDATE'd (find-or-create on first use) so concurrent posts of one
# series are serialised and numbers are consecutive + gapless; the increment
# lives in the caller's posting transaction, so a rollback releases the number.
# ---------------------------------------------------------------------------
class SqlNumberingRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def next_number(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    voucher_type_id: uuid.UUID, fy_id: uuid.UUID,
                    prefix: str, width: int) -> str:
        # Lock the series row (create it on first use for this company×type×FY).
        seq = self._s.scalar(
            select(m.VoucherNumberSequence)
            .where(m.VoucherNumberSequence.company_id == company_id,
                   m.VoucherNumberSequence.voucher_type_id == voucher_type_id,
                   m.VoucherNumberSequence.fy_id == fy_id)
            .with_for_update())
        if seq is None:
            # First number of this series. Insert, then re-SELECT FOR UPDATE so
            # the row is lock-held for this transaction (a concurrent inserter
            # collides on the series UNIQUE and retries into the locked branch).
            try:
                with self._s.begin_nested():
                    seq = m.VoucherNumberSequence(
                        org_id=org_id, company_id=company_id,
                        voucher_type_id=voucher_type_id, fy_id=fy_id,
                        last_number=0, prefix=prefix, width=width)
                    self._s.add(seq)
                    self._s.flush()
            except IntegrityError:
                seq = None
            seq = self._s.scalar(
                select(m.VoucherNumberSequence)
                .where(m.VoucherNumberSequence.company_id == company_id,
                       m.VoucherNumberSequence.voucher_type_id == voucher_type_id,
                       m.VoucherNumberSequence.fy_id == fy_id)
                .with_for_update())
        seq.last_number += 1
        self._s.flush()
        return format_voucher_number(seq.prefix, seq.last_number, seq.width)


# ---------------------------------------------------------------------------
# The immutable posted journal (Phase C2, ADR-0020). Append-only: the sole write
# is add_entries (one voucher's journal, at POST); no update/delete exists here
# and the DB trigger (C2 migration) rejects mutation even via raw SQL. Reads feed
# verification + the trial balance (C4). RLS already scopes every query.
# ---------------------------------------------------------------------------
class SqlLedgerEntryRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add_entries(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    fy_id: uuid.UUID, voucher_id: uuid.UUID,
                    posted_by: Optional[uuid.UUID], posted_at: datetime,
                    entries: List[LedgerEntryInput]) -> List[dto.LedgerEntry]:
        rows = [
            m.LedgerEntry(
                org_id=org_id, company_id=company_id, fy_id=fy_id,
                voucher_id=voucher_id, ledger_id=e.ledger_id,
                period_id=e.period_id, line_no=e.line_no,
                entry_date=e.entry_date, debit=e.debit, credit=e.credit,
                narration=e.narration, bill_ref=e.bill_ref,
                bill_type=e.bill_type, cost_centre_id=e.cost_centre_id,
                posted_by=posted_by, posted_at=posted_at)
            for e in entries]
        self._s.add_all(rows)
        self._s.flush()
        for r in rows:
            self._s.refresh(r)
        return [_ledger_entry(r) for r in rows]

    def list_for_voucher(self, voucher_id: uuid.UUID) -> List[dto.LedgerEntry]:
        stmt = (select(m.LedgerEntry)
                .where(m.LedgerEntry.voucher_id == voucher_id)
                .order_by(m.LedgerEntry.line_no))
        return [_ledger_entry(e) for e in self._s.scalars(stmt)]

    def list_for_company(self, company_id: uuid.UUID) -> List[dto.LedgerEntry]:
        stmt = (select(m.LedgerEntry)
                .where(m.LedgerEntry.company_id == company_id)
                .order_by(m.LedgerEntry.entry_date, m.LedgerEntry.line_no))
        return [_ledger_entry(e) for e in self._s.scalars(stmt)]

    def list_for_ledger(self, ledger_id: uuid.UUID, *,
                        fy_id: Optional[uuid.UUID] = None,
                        as_of: Optional[date] = None) -> List[dto.LedgerEntry]:
        # One ledger's posted lines (oldest first) for the ledger view (C4.4).
        # Uses the (company_id, ledger_id) index; RLS scopes to the company.
        stmt = select(m.LedgerEntry).where(m.LedgerEntry.ledger_id == ledger_id)
        if fy_id is not None:
            stmt = stmt.where(m.LedgerEntry.fy_id == fy_id)
        if as_of is not None:
            stmt = stmt.where(m.LedgerEntry.entry_date <= as_of)
        stmt = stmt.order_by(m.LedgerEntry.entry_date, m.LedgerEntry.line_no)
        return [_ledger_entry(e) for e in self._s.scalars(stmt)]

    def ledger_balances(self, fy_id: uuid.UUID, *,
                        as_of: Optional[date] = None) -> List[LedgerBalance]:
        # Per-ledger SUM(debit)/SUM(credit) over a FY's posted journal, in
        # Decimal (NUMERIC aggregates stay Decimal). Uses the (company_id,
        # ledger_id) index via the fy filter; RLS already scopes to the company.
        # ``as_of`` confines the sum to entries dated on or before that date
        # (the as-of-date trial balance, C4.1).
        stmt = (select(m.LedgerEntry.ledger_id,
                       func.coalesce(func.sum(m.LedgerEntry.debit), 0),
                       func.coalesce(func.sum(m.LedgerEntry.credit), 0))
                .where(m.LedgerEntry.fy_id == fy_id))
        if as_of is not None:
            stmt = stmt.where(m.LedgerEntry.entry_date <= as_of)
        stmt = stmt.group_by(m.LedgerEntry.ledger_id)
        return [LedgerBalance(ledger_id=lid, debit_total=Decimal(d),
                              credit_total=Decimal(c))
                for lid, d, c in self._s.execute(stmt)]

    def balances(self, fy_id: uuid.UUID, *, opening: Optional[bool] = None,
                 before: Optional[date] = None,
                 ledger_ids: Optional[Collection[uuid.UUID]] = None
                 ) -> List[LedgerBalance]:
        # One aggregate (plan 0011 BE4). Opening vs movement is split by the
        # voucher TYPE: every entry of an OPENING_BALANCE-type voucher (a
        # cancelled/regenerated opening and its contra net to zero).
        le = m.LedgerEntry
        stmt = (select(le.ledger_id, func.coalesce(func.sum(le.debit), 0),
                       func.coalesce(func.sum(le.credit), 0))
                .where(le.fy_id == fy_id))
        if opening is not None:
            stmt = (stmt.join(m.Voucher, m.Voucher.id == le.voucher_id)
                    .join(m.VoucherType,
                          m.VoucherType.id == m.Voucher.voucher_type_id))
            is_opening = m.VoucherType.code == CODE_OPENING_BALANCE
            stmt = stmt.where(is_opening if opening else ~is_opening)
        if before is not None:
            stmt = stmt.where(le.entry_date < before)
        if ledger_ids is not None:
            stmt = stmt.where(le.ledger_id.in_(list(ledger_ids)))
        stmt = stmt.group_by(le.ledger_id)
        return [LedgerBalance(ledger_id=lid, debit_total=Decimal(d),
                              credit_total=Decimal(c))
                for lid, d, c in self._s.execute(stmt)]


    def statement_lines(self, ledger_id: uuid.UUID, fy_id: uuid.UUID, *,
                        date_from: date, date_to: date,
                        limit: int) -> List[StatementLine]:
        le, v, vt = m.LedgerEntry, m.Voucher, m.VoucherType
        stmt = (select(le.entry_date, le.voucher_id, le.line_no, le.debit,
                       le.credit, le.narration, v.number, v.status,
                       v.narration, vt.name, v.posted_at)
                .join(v, v.id == le.voucher_id)
                .join(vt, vt.id == v.voucher_type_id)
                .where(le.ledger_id == ledger_id, le.fy_id == fy_id,
                       le.entry_date >= date_from, le.entry_date <= date_to,
                       vt.code != CODE_OPENING_BALANCE)
                .order_by(le.entry_date, v.posted_at, le.voucher_id,
                          le.line_no)
                .limit(limit))
        return [StatementLine(
            entry_date=r[0], voucher_id=r[1], line_no=r[2], debit=r[3],
            credit=r[4], narration=r[5], voucher_number=r[6],
            voucher_status=r[7], voucher_narration=r[8],
            voucher_type_name=r[9], posted_at=r[10])
            for r in self._s.execute(stmt)]

    def named_entries(self, voucher_ids: Collection[uuid.UUID]
                      ) -> List[NamedEntry]:
        if not voucher_ids:
            return []
        le = m.LedgerEntry
        stmt = (select(le.voucher_id, le.line_no, le.ledger_id, m.Ledger.name,
                       le.debit, le.credit)
                .join(m.Ledger, m.Ledger.id == le.ledger_id)
                .where(le.voucher_id.in_(list(voucher_ids)))
                .order_by(le.voucher_id, le.line_no))
        return [NamedEntry(voucher_id=a, line_no=b, ledger_id=c, ledger_name=d,
                           debit=e, credit=f)
                for a, b, c, d, e, f in self._s.execute(stmt)]

    @staticmethod
    def _day_book_filter(stmt, fy_id: uuid.UUID, date_from: date,
                         date_to: date, q: Optional[str],
                         include_cancelled: bool):
        """The Day Book's voucher set (plan 0014 D7/D10) on a statement over
        ``ledger_entries``. ``q`` is a bound ILIKE parameter with ``\``, ``%``
        and ``_`` escaped, so it only ever matches literally. It selects whole
        vouchers, never single lines (the amount stays the voucher's)."""
        le, v, vt = m.LedgerEntry, m.Voucher, m.VoucherType
        stmt = (stmt.join(v, v.id == le.voucher_id)
                .join(vt, vt.id == v.voucher_type_id)
                .where(le.fy_id == fy_id, le.entry_date >= date_from,
                       le.entry_date <= date_to))
        if not include_cancelled:
            stmt = stmt.where(v.status != "cancelled",
                              v.id.not_in(_cancel_contra_ids()))
        if q:
            escaped = (q.replace("\\", "\\\\").replace("%", "\\%")
                       .replace("_", "\\_"))
            pattern = f"%{escaped}%"
            pl, led, party = aliased(le), aliased(m.Ledger), aliased(m.Party)
            by_party = (select(pl.voucher_id)
                        .join(led, led.id == pl.ledger_id)
                        .join(party, party.id == led.party_id)
                        .where(pl.fy_id == fy_id,
                               party.name.ilike(pattern, escape="\\")))
            stmt = stmt.where(or_(v.number.ilike(pattern, escape="\\"),
                                  vt.name.ilike(pattern, escape="\\"),
                                  v.narration.ilike(pattern, escape="\\"),
                                  v.id.in_(by_party)))
        return stmt

    def day_book_rows(self, fy_id: uuid.UUID, *, date_from: date,
                      date_to: date, q: Optional[str],
                      include_cancelled: bool, limit: int,
                      offset: int) -> List[DayBookRow]:
        le, v, vt = m.LedgerEntry, m.Voucher, m.VoucherType
        # a ledger counts once however many lines it has on the voucher
        party_ledger = case((m.Ledger.party_id.is_not(None), m.Ledger.id))
        stmt = select(
            v.id, v.number, le.entry_date, vt.code, vt.name, v.status,
            v.narration, func.sum(le.debit),
            func.count(party_ledger.distinct()), func.max(m.Party.name),
            v.id.in_(_cancel_contra_ids()), v.reversal_voucher_id,
            v.reverses_voucher_id, v.cancelled_by_voucher_id,
            vt.nature, v.party_invoice_no, v.external_invoice_no,
            v.party_gstin)
        stmt = self._day_book_filter(stmt, fy_id, date_from, date_to, q,
                                     include_cancelled)
        stmt = (stmt.join(m.Ledger, m.Ledger.id == le.ledger_id)
                .outerjoin(m.Party, m.Party.id == m.Ledger.party_id)
                .group_by(v.id, vt.id, le.entry_date)
                .order_by(le.entry_date, v.posted_at,
                          v.number.asc().nulls_last(), v.id)
                .limit(limit).offset(offset))
        return [DayBookRow(
            voucher_id=r[0], number=r[1], entry_date=r[2], type_code=r[3],
            type_name=r[4], status=r[5], narration=r[6], amount=Decimal(r[7]),
            parties=r[8], party_name=r[9] if r[8] == 1 else None,
            is_cancel_contra=bool(r[10]), reversed_by=r[11], reverses=r[12],
            cancelled_by=r[13],
            invoice_no=gst_detail.invoice_no(r[14], r[15], r[16], r[1]),
            party_gstin=r[17]) for r in self._s.execute(stmt)]

    def day_book_totals(self, fy_id: uuid.UUID, *, date_from: date,
                        date_to: date, q: Optional[str],
                        include_cancelled: bool) -> Tuple[int, Decimal]:
        le = m.LedgerEntry
        stmt = select(func.count(le.voucher_id.distinct()),
                      func.coalesce(func.sum(le.debit), 0)).select_from(le)
        stmt = self._day_book_filter(stmt, fy_id, date_from, date_to, q,
                                     include_cancelled)
        count, total = self._s.execute(stmt).one()
        return count, Decimal(total)


# ---------------------------------------------------------------------------
# Audit trail (Phase C4) — append-only. The sole write is ``record`` (called by
# the engine services on a state change); reads feed the audit drill-down. RLS
# already scopes every query to the active company; ``record`` writes org/company
# so the RLS WITH CHECK is satisfied.
# ---------------------------------------------------------------------------
class SqlAuditLogRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def record(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               actor_user_id: Optional[uuid.UUID], entity_type: str,
               entity_id: uuid.UUID, action: str,
               before: Optional[dict] = None, after: Optional[dict] = None,
               reason: Optional[str] = None) -> dto.AuditLog:
        a = m.AuditLog(
            org_id=org_id, company_id=company_id, actor_user_id=actor_user_id,
            entity_type=entity_type, entity_id=entity_id, action=action,
            before_json=before, after_json=after, reason=reason)
        self._s.add(a)
        self._s.flush()
        self._s.refresh(a)
        return _audit_log(a)

    def list_for_company(self, company_id: uuid.UUID, *,
                         entity_type: Optional[str] = None,
                         entity_id: Optional[uuid.UUID] = None
                         ) -> List[dto.AuditLog]:
        stmt = select(m.AuditLog).where(m.AuditLog.company_id == company_id)
        if entity_type is not None:
            stmt = stmt.where(m.AuditLog.entity_type == entity_type)
        if entity_id is not None:
            stmt = stmt.where(m.AuditLog.entity_id == entity_id)
        stmt = stmt.order_by(m.AuditLog.created_at.desc())
        return [_audit_log(a) for a in self._s.scalars(stmt)]


class SqlStockMappingRepo:
    """Stock item mappings (plan 0012b). RLS scopes every statement."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, mapping_id: uuid.UUID) -> Optional[dto.StockMapping]:
        x = self._s.get(m.StockItemMapping, mapping_id)
        return _stock_mapping(x) if x else None

    @staticmethod
    def _scope(company_id, party_id, key):
        M = m.StockItemMapping
        return [M.company_id == company_id, M.description_key == key,
                M.party_id.is_(None) if party_id is None
                else M.party_id == party_id]

    def find(self, company_id, party_id, description_key):
        x = self._s.scalar(select(m.StockItemMapping).where(
            *self._scope(company_id, party_id, description_key)))
        return _stock_mapping(x) if x else None

    def list_for_company(self, company_id, *, stock_item_id=None,
                         not_stock=False, party_id=None):
        M = m.StockItemMapping
        stmt = select(M).where(M.company_id == company_id)
        if stock_item_id is not None:
            stmt = stmt.where(M.stock_item_id == stock_item_id)
        if not_stock:
            stmt = stmt.where(M.stock_item_id.is_(None))
        if party_id is not None:
            stmt = stmt.where(M.party_id == party_id)
        stmt = stmt.order_by(M.description_key, M.party_id.is_not(None),
                             M.id)
        return [_stock_mapping(x) for x in self._s.scalars(stmt)]

    def list_for_item(self, item_id):
        M = m.StockItemMapping
        stmt = (select(M).where(M.stock_item_id == item_id)
                .order_by(M.description_key, M.id))
        return [_stock_mapping(x) for x in self._s.scalars(stmt)]

    def upsert(self, *, org_id, company_id, party_id, description_key,
               stock_item_id, source_document_id, actor_user_id):
        M = m.StockItemMapping
        # Lock an existing row so the returned ``before`` is the row we update.
        existing = self._s.scalar(select(M).where(
            *self._scope(company_id, party_id, description_key)
        ).with_for_update())
        before = _stock_mapping(existing) if existing else None
        if existing is not None and existing.stock_item_id == stock_item_id:
            return UpsertResult(before, before, False)
        scope_where = (M.party_id.is_(None) if party_id is None
                       else M.party_id.is_not(None))
        index_elements = (["company_id", "description_key"] if party_id is None
                          else ["company_id", "party_id", "description_key"])
        ins = pg_insert(M).values(
            org_id=org_id, company_id=company_id, party_id=party_id,
            description_key=description_key, stock_item_id=stock_item_id,
            source_document_id=source_document_id, created_by=actor_user_id,
            updated_by=actor_user_id)
        ins = ins.on_conflict_do_update(
            index_elements=index_elements, index_where=scope_where,
            set_={"stock_item_id": stock_item_id,
                  "source_document_id": source_document_id,
                  "updated_by": actor_user_id, "updated_at": func.now()})
        row = self._s.execute(ins.returning(M.id)).scalar_one()
        self._s.expire_all()
        x = self._s.get(M, row)
        return UpsertResult(_stock_mapping(x), before, True)

    def delete(self, mapping_id):
        x = self._s.get(m.StockItemMapping, mapping_id)
        if x is None:
            return False
        self._s.delete(x)
        self._s.flush()
        return True


class SqlStockGroupRepo:
    """Stock groups (plan 0015). RLS scopes every statement to the active
    company."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def lock_company(self, company_id: uuid.UUID) -> None:
        self._s.execute(select(m.Company.id).where(m.Company.id == company_id)
                        .with_for_update(key_share=True))

    def get(self, group_id: uuid.UUID) -> Optional[dto.StockGroup]:
        x = self._s.get(m.StockGroup, group_id)
        return _stock_group(x) if x else None

    def list_for_company(self,
                         company_id: uuid.UUID) -> List[dto.StockGroup]:
        stmt = (select(m.StockGroup)
                .where(m.StockGroup.company_id == company_id)
                .order_by(func.lower(m.StockGroup.name), m.StockGroup.id))
        return [_stock_group(x) for x in self._s.scalars(stmt)]

    def _save(self, x: m.StockGroup, changes: dict) -> None:
        name = changes.get("name", x.name)
        try:
            with self._s.begin_nested():
                for k, v in changes.items():
                    setattr(x, k, v)
                self._s.add(x)
                self._s.flush()
        except IntegrityError as exc:
            if _violated(exc) == "uq_stock_groups_company_lower_name":
                raise DuplicateStockGroupName(name) from exc
            raise

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
               parent_id: Optional[uuid.UUID], name: str,
               hsn_sac: Optional[str], gst_rate: Optional[Decimal],
               created_by: Optional[uuid.UUID],
               cess_rate: Optional[Decimal] = None) -> dto.StockGroup:
        x = m.StockGroup(org_id=org_id, company_id=company_id,
                         parent_id=parent_id, name=name, hsn_sac=hsn_sac,
                         gst_rate=gst_rate, created_by=created_by,
                         cess_rate=cess_rate)
        self._save(x, {})
        self._s.refresh(x)
        return _stock_group(x)

    def update(self, group_id: uuid.UUID, changes: dict) -> dto.StockGroup:
        x = self._s.get(m.StockGroup, group_id)
        if x is None:
            raise LookupError(f"stock group {group_id} not found")
        self._save(x, changes)
        self._s.refresh(x)
        return _stock_group(x)

    def delete(self, group_id: uuid.UUID) -> None:
        x = self._s.get(m.StockGroup, group_id)
        if x is None:
            return
        try:
            with self._s.begin_nested():
                self._s.delete(x)
                self._s.flush()
        except IntegrityError as exc:      # the RESTRICT foreign keys
            raise StockGroupInUse(str(group_id)) from exc

    def item_counts(self, company_id: uuid.UUID) -> Dict[uuid.UUID, int]:
        stmt = (select(m.StockItem.group_id, func.count())
                .where(m.StockItem.company_id == company_id,
                       m.StockItem.group_id.is_not(None))
                .group_by(m.StockItem.group_id))
        return {gid: n for gid, n in self._s.execute(stmt)}


class SqlStockRepo:
    """Stock items + the append-only stock journal (plan 0012). RLS scopes
    every statement to the active company."""

    def __init__(self, session: Session) -> None:
        self._s = session

    # --- items ---------------------------------------------------------------
    def get_item(self, item_id: uuid.UUID) -> Optional[dto.StockItem]:
        x = self._s.get(m.StockItem, item_id)
        return _stock_item(x) if x else None

    def get_items(self, item_ids: Collection[uuid.UUID]
                  ) -> Dict[uuid.UUID, dto.StockItem]:
        ids = list(set(item_ids))
        if not ids:
            return {}
        stmt = select(m.StockItem).where(m.StockItem.id.in_(ids))
        return {x.id: _stock_item(x) for x in self._s.scalars(stmt)}

    def list_items(self, company_id: uuid.UUID) -> List[dto.StockItem]:
        stmt = (select(m.StockItem)
                .where(m.StockItem.company_id == company_id)
                .order_by(func.lower(m.StockItem.name), m.StockItem.id))
        return [_stock_item(x) for x in self._s.scalars(stmt)]

    def _flush_named(self, x: m.StockItem, name: str) -> None:
        try:
            with self._s.begin_nested():
                self._s.add(x)
                self._s.flush()
        except IntegrityError as exc:
            if _violated(exc) == "uq_stock_items_company_lower_name":
                raise DuplicateStockItemName(name) from exc
            raise

    def create_item(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    name: str, unit: str, hsn_sac: Optional[str],
                    gst_rate: Decimal, reorder_level: Optional[Decimal],
                    created_by: Optional[uuid.UUID],
                    group_id: Optional[uuid.UUID] = None,
                    cess_rate: Optional[Decimal] = None) -> dto.StockItem:
        x = m.StockItem(org_id=org_id, company_id=company_id, name=name,
                        unit=unit, hsn_sac=hsn_sac, gst_rate=gst_rate,
                        reorder_level=reorder_level, created_by=created_by,
                        group_id=group_id, cess_rate=cess_rate)
        self._flush_named(x, name)
        self._s.refresh(x)
        return _stock_item(x)

    def update_item(self, item_id: uuid.UUID, changes: dict) -> dto.StockItem:
        x = self._s.get(m.StockItem, item_id)
        if x is None:
            raise LookupError(f"stock item {item_id} not found")
        try:
            with self._s.begin_nested():
                for k, v in changes.items():
                    setattr(x, k, v)
                self._s.flush()
        except IntegrityError as exc:
            # changes made inside the rolled-back savepoint are expired
            if _violated(exc) == "uq_stock_items_company_lower_name":
                raise DuplicateStockItemName(changes.get("name")) from exc
            raise
        self._s.refresh(x)
        return _stock_item(x)

    def delete_item(self, item_id: uuid.UUID) -> bool:
        x = self._s.get(m.StockItem, item_id)
        if x is None:
            return False
        try:
            with self._s.begin_nested():
                self._s.delete(x)
                self._s.flush()
        except IntegrityError as exc:
            raise StockItemInUse(f"stock item {item_id} is referenced") from exc
        return True

    def lock_items(self, item_ids: Collection[uuid.UUID], *,
                   exclusive: bool) -> None:
        ids = sorted(set(item_ids))          # one lock order → no deadlock
        if not ids:
            return
        stmt = (select(m.StockItem.id).where(m.StockItem.id.in_(ids))
                .order_by(m.StockItem.id))
        stmt = (stmt.with_for_update() if exclusive
                else stmt.with_for_update(read=True))
        self._s.execute(stmt).all()

    def used_item_ids(self, company_id: uuid.UUID,
                      item_ids: Optional[Collection[uuid.UUID]] = None
                      ) -> set:
        in_lines = (select(m.VoucherItemLine.id)
                    .where(m.VoucherItemLine.stock_item_id == m.StockItem.id)
                    .exists())
        in_entries = (select(m.StockEntry.id)
                      .where(m.StockEntry.stock_item_id == m.StockItem.id)
                      .exists())
        stmt = select(m.StockItem.id).where(
            m.StockItem.company_id == company_id, or_(in_lines, in_entries))
        if item_ids is not None:
            stmt = stmt.where(m.StockItem.id.in_(list(item_ids)))
        return set(self._s.scalars(stmt))

    # --- journal -------------------------------------------------------------
    def add_entries(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    fy_id: uuid.UUID, voucher_id: uuid.UUID,
                    entry_date: date,
                    entries: List[StockEntryInput]) -> List[dto.StockEntry]:
        rows = [m.StockEntry(
            org_id=org_id, company_id=company_id, fy_id=fy_id,
            voucher_id=voucher_id, voucher_item_line_id=e.voucher_item_line_id,
            stock_item_id=e.stock_item_id, entry_date=entry_date, kind=e.kind,
            qty=e.qty, value=e.value, offsets_entry_id=e.offsets_entry_id)
            for e in entries]
        self._s.add_all(rows)
        self._s.flush()
        return [_stock_entry(r) for r in rows]

    def entries_for_item_lines(self, line_ids: Collection[uuid.UUID]
                               ) -> Dict[uuid.UUID, dto.StockEntry]:
        ids = list(set(line_ids))
        if not ids:
            return {}
        stmt = select(m.StockEntry).where(
            m.StockEntry.voucher_item_line_id.in_(ids))
        return {e.voucher_item_line_id: _stock_entry(e)
                for e in self._s.scalars(stmt)}

    def entries_for_voucher(self, voucher_id: uuid.UUID
                            ) -> List[dto.StockEntry]:
        stmt = (select(m.StockEntry)
                .join(m.VoucherItemLine,
                      m.VoucherItemLine.id == m.StockEntry.voucher_item_line_id)
                .where(m.StockEntry.voucher_id == voucher_id)
                .order_by(m.VoucherItemLine.line_no))
        return [_stock_entry(e) for e in self._s.scalars(stmt)]

    def entries_for_item(self, item_id: uuid.UUID,
                         fy_id: uuid.UUID) -> List[dto.StockEntry]:
        stmt = (select(m.StockEntry)
                .where(m.StockEntry.stock_item_id == item_id,
                       m.StockEntry.fy_id == fy_id)
                .order_by(m.StockEntry.entry_date, m.StockEntry.created_at,
                          m.StockEntry.id))
        return [_stock_entry(e) for e in self._s.scalars(stmt)]

    def totals(self, fy_id: uuid.UUID, *, as_of: Optional[date] = None,
               item_ids: Optional[Collection[uuid.UUID]] = None
               ) -> List[ItemTotals]:
        se = m.StockEntry

        def s(col, *kinds):
            return func.coalesce(func.sum(case((se.kind.in_(kinds), col),
                                               else_=0)), 0)
        # plan 0018 B: a purchase return (qty/value −) reduces what was
        # bought, a sales return (+) reduces what was sold
        stmt = (select(se.stock_item_id,
                       s(se.qty, "opening"), s(se.value, "opening"),
                       s(se.qty, "purchase", "purchase_return"),
                       s(se.value, "purchase", "purchase_return"),
                       s(se.qty, "sales", "sales_return"),
                       s(se.value, "sales", "sales_return"))
                .where(se.fy_id == fy_id))
        if as_of is not None:
            stmt = stmt.where(se.entry_date <= as_of)
        if item_ids is not None:
            stmt = stmt.where(se.stock_item_id.in_(list(item_ids)))
        stmt = stmt.group_by(se.stock_item_id)
        return [ItemTotals(stock_item_id=iid, open_qty=Decimal(oq),
                           open_value=Decimal(ov), pur_qty=Decimal(pq),
                           pur_value=Decimal(pv), sales_qty=Decimal(sq),
                           sales_value=Decimal(sv))
                for iid, oq, ov, pq, pv, sq, sv in self._s.execute(stmt)]

    def net_qty_before(self, item_id: uuid.UUID, fy_id: uuid.UUID,
                       before: date) -> Decimal:
        se = m.StockEntry
        stmt = select(func.coalesce(func.sum(se.qty), 0)).where(
            se.stock_item_id == item_id, se.fy_id == fy_id,
            or_(se.entry_date < before, se.kind == "opening"))
        return Decimal(self._s.scalar(stmt))

    def movements(self, item_id: uuid.UUID, fy_id: uuid.UUID, *,
                  date_from: date, date_to: date,
                  limit: int) -> List[MovementRow]:
        se, v, vt = m.StockEntry, m.Voucher, m.VoucherType
        party = (select(m.Ledger.name)
                 .join(m.VoucherLine, m.VoucherLine.ledger_id == m.Ledger.id)
                 .where(m.VoucherLine.voucher_id == v.id,
                        m.Ledger.party_id.is_not(None))
                 .order_by(m.VoucherLine.line_no).limit(1)
                 .correlate(v).scalar_subquery())
        stmt = (select(se.entry_date, v.id, v.number, vt.name, party, se.qty,
                       se.value, se.offsets_entry_id.is_not(None))
                .join(v, v.id == se.voucher_id)
                .join(vt, vt.id == v.voucher_type_id)
                .join(m.VoucherItemLine,
                      m.VoucherItemLine.id == se.voucher_item_line_id)
                .where(se.stock_item_id == item_id, se.fy_id == fy_id,
                       se.kind != "opening",
                       se.entry_date >= date_from, se.entry_date <= date_to)
                .order_by(se.entry_date, v.posted_at,
                          se.offsets_entry_id.is_not(None), v.created_at,
                          v.id, m.VoucherItemLine.line_no)
                .limit(limit))
        return [MovementRow(entry_date=d, voucher_id=vid, voucher_number=num,
                            voucher_type_name=tname, party_name=pname,
                            qty=Decimal(q), value=Decimal(val),
                            is_contra=bool(contra))
                for d, vid, num, tname, pname, q, val, contra
                in self._s.execute(stmt)]


# ---------------------------------------------------------------------------
# Retention of stored originals (plan 0021, ADR-0043)
# ---------------------------------------------------------------------------
class SqlRetentionRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def context(self, company_id: uuid.UUID
                ) -> Optional[RetentionContext]:
        row = self._s.execute(
            select(m.Company.org_id, m.Company.document_retention_years,
                   m.Company.fy_start,
                   m.Organization.document_retention_years)
            .join(m.Organization, m.Organization.id == m.Company.org_id)
            .where(m.Company.id == company_id)).one_or_none()
        if row is None:
            return None
        org_id, company_years, fy_start, org_years = row
        fys = self._s.execute(
            select(m.FinancialYear.start_date, m.FinancialYear.end_date)
            .where(m.FinancialYear.company_id == company_id)
            .order_by(m.FinancialYear.start_date)).all()
        return RetentionContext(
            org_id=org_id, company_id=company_id,
            company_years=company_years, org_years=org_years,
            fy_start=fy_start, fy_rows=tuple((s, e) for s, e in fys))

    def _stamped(self, *where, books_only: bool = False,
                 limit: Optional[int] = None) -> List[StampedDocument]:
        last = (select(m.Voucher.source_document_id.label("doc_id"),
                       func.max(m.Voucher.date).label("last_date"))
                .where(m.Voucher.source_document_id.is_not(None))
                .group_by(m.Voucher.source_document_id).subquery())
        d = m.Document
        stmt = (select(d.id, d.storage_ref, d.original_deleted_at, d.status,
                       d.discarded_at, d.updated_at, d.retain_until,
                       d.retention_class, last.c.last_date)
                .select_from(d)
                .join(last, last.c.doc_id == d.id, isouter=not books_only)
                .where(*where).order_by(d.created_at, d.id))
        if limit is not None:
            stmt = stmt.limit(limit)
        out: List[StampedDocument] = []
        for (doc_id, ref, deleted_at, status, discarded_at, updated_at,
             until, klass, last_date) in self._s.execute(stmt):
            out.append(StampedDocument(
                document_id=doc_id,
                facts=retention_rules.Facts(
                    has_original=ref is not None and deleted_at is None,
                    status=status,
                    discarded_on=(retention_rules.ist_date(discarded_at)
                                  if discarded_at else None),
                    status_changed_on=(retention_rules.ist_date(updated_at)
                                       if updated_at else None),
                    last_voucher_date=last_date),
                retain_until=until, retention_class=klass))
        return out

    def documents(self, document_ids: Sequence[uuid.UUID]
                  ) -> List[StampedDocument]:
        if not document_ids:
            return []
        return self._stamped(m.Document.id.in_(list(document_ids)))

    def company_documents(self, company_id: uuid.UUID, *,
                          books_only: bool = False,
                          unstamped_only: bool = False,
                          limit: Optional[int] = None
                          ) -> List[StampedDocument]:
        where = [m.Document.company_id == company_id,
                 m.Document.storage_ref.is_not(None),
                 m.Document.original_deleted_at.is_(None)]
        if unstamped_only:
            where.append(m.Document.retain_until.is_(None))
        return self._stamped(*where, books_only=books_only, limit=limit)

    def stamp(self, document_id: uuid.UUID, *, retain_until: Optional[date],
              retention_class: Optional[str]) -> None:
        # updated_at is named so the column's onupdate does not fire: it is the
        # status-change clock of failed / duplicate uploads.
        self._s.execute(
            update(m.Document).where(m.Document.id == document_id)
            .values(retain_until=retain_until,
                    retention_class=retention_class,
                    updated_at=m.Document.updated_at)
            .execution_options(synchronize_session="fetch"))

    def set_company_years(self, company_id: uuid.UUID,
                          years: Optional[int]) -> None:
        self._s.execute(update(m.Company).where(m.Company.id == company_id)
                        .values(document_retention_years=years))

    def set_org_years(self, org_id: uuid.UUID, years: int) -> None:
        self._s.execute(update(m.Organization)
                        .where(m.Organization.id == org_id)
                        .values(document_retention_years=years))

    def following_company_ids(self, org_id: uuid.UUID) -> List[uuid.UUID]:
        return list(self._s.scalars(
            select(m.Company.id).where(
                m.Company.org_id == org_id,
                m.Company.document_retention_years.is_(None))
            .order_by(m.Company.id)))

    def lock_due(self, company_id: uuid.UUID, *, as_of: date, limit: int,
                 exclude: Sequence[uuid.UUID] = ()) -> List[uuid.UUID]:
        d = m.Document
        stmt = (select(d.id)
                .where(d.company_id == company_id,
                       d.retain_until <= as_of,
                       d.storage_ref.is_not(None),
                       d.original_deleted_at.is_(None))
                .order_by(d.retain_until, d.id).limit(limit)
                .with_for_update(skip_locked=True))
        if exclude:
            stmt = stmt.where(d.id.not_in(list(exclude)))
        return list(self._s.scalars(stmt))

    def mark_original_deleted(self, document_id: uuid.UUID, *,
                              at: datetime) -> None:
        # updated_at is named so the column's onupdate does not fire.
        self._s.execute(
            update(m.Document).where(m.Document.id == document_id)
            .values(storage_ref=None, original_deleted_at=at,
                    updated_at=m.Document.updated_at)
            .execution_options(synchronize_session="fetch"))


class SqlPlatformSettingsRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, key: str) -> Optional[dto.PlatformSetting]:
        row = self._s.get(m.PlatformSetting, key)
        return None if row is None else dto.PlatformSetting(
            key=row.key, value=row.value, updated_at=row.updated_at,
            updated_by=row.updated_by)

    def set(self, key: str, value: dict,
            actor: Optional[uuid.UUID]) -> dto.PlatformSetting:
        row = self._s.get(m.PlatformSetting, key)
        if row is None:
            row = m.PlatformSetting(key=key)
            self._s.add(row)
        row.value, row.updated_by, row.updated_at = value, actor, func.now()
        self._s.flush()
        self._s.refresh(row)
        return self.get(key)
