"""SQLAlchemy adapter for ``AdminReadRepo`` (plan 0023). Identity plane only —
no tenant table is read here."""
from __future__ import annotations

import uuid
from typing import List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.domain import user_status

from . import models as m


def _iso(value) -> Optional[str]:
    return None if value is None else value.isoformat()


def _id(value) -> Optional[str]:
    return None if value is None else str(value)


def _contains(column, q: str):
    return func.lower(column).contains(q.lower(), autoescape=True)


def _org_select():
    companies = (select(func.count()).select_from(m.Company)
                 .where(m.Company.org_id == m.Organization.id)
                 .scalar_subquery())
    # everyone a suspension would sign out, whatever their membership status
    members = (select(func.count(m.Membership.user_id.distinct()))
               .where(m.Membership.org_id == m.Organization.id)
               .scalar_subquery())
    return select(m.Organization, companies, members)


def _org_row(row) -> dict:
    o, company_count, member_count = row
    return {"id": str(o.id), "name": o.name, "org_type": o.org_type,
            "status": o.status, "created_at": _iso(o.created_at),
            "company_count": company_count, "member_count": member_count,
            "suspended_at": _iso(o.suspended_at)}


def _user_select():
    orgs = (select(func.count(m.Membership.org_id.distinct()))
            .where(m.Membership.user_id == m.User.id).scalar_subquery())
    return select(m.User, orgs)


def _user_row(row) -> dict:
    u, org_count = row
    return {"id": str(u.id), "email": u.email, "name": u.name,
            "status": u.status, "is_platform_admin": u.is_platform_admin,
            "created_at": _iso(u.created_at), "org_count": org_count}


class SqlAdminReadRepo:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _count(self, model, *where) -> int:
        return self._s.scalar(
            select(func.count()).select_from(model).where(*where))

    def overview(self) -> dict:
        return {
            "orgs": {"total": self._count(m.Organization),
                     "suspended": self._count(
                         m.Organization,
                         m.Organization.status == "suspended")},
            "companies": {"total": self._count(m.Company)},
            "users": {"total": self._count(m.User),
                      "suspended": self._count(
                          m.User, m.User.status.in_(user_status.BLOCKED)),
                      "platform_admins": self._count(
                          m.User, m.User.is_platform_admin)},
        }

    def list_orgs(self, *, q: Optional[str], status: Optional[str],
                  limit: int, offset: int) -> Tuple[List[dict], int]:
        where = []
        if q:
            where.append(_contains(m.Organization.name, q))
        if status:
            where.append(m.Organization.status == status)
        rows = self._s.execute(
            _org_select().where(*where)
            .order_by(func.lower(m.Organization.name), m.Organization.id)
            .limit(limit).offset(offset))
        return ([_org_row(r) for r in rows],
                self._count(m.Organization, *where))

    def org_summary(self, org_id: uuid.UUID) -> Optional[dict]:
        row = self._s.execute(
            _org_select().where(m.Organization.id == org_id)).first()
        return None if row is None else _org_row(row)

    def org_companies(self, org_id: uuid.UUID) -> List[dict]:
        rows = self._s.scalars(
            select(m.Company).where(m.Company.org_id == org_id)
            .order_by(m.Company.name, m.Company.id))
        return [{"id": str(c.id), "name": c.name, "gstin": c.gstin,
                 "created_at": _iso(c.created_at)} for c in rows]

    def companies(self, org_id: Optional[uuid.UUID] = None) -> List[dict]:
        stmt = (select(m.Company, m.Organization)
                .join(m.Organization,
                      m.Organization.id == m.Company.org_id)
                .order_by(func.lower(m.Organization.name), m.Organization.id,
                          func.lower(m.Company.name), m.Company.id))
        if org_id is not None:
            stmt = stmt.where(m.Organization.id == org_id)
        return [{"org_id": o.id, "org_name": o.name, "org_status": o.status,
                 "company_id": c.id, "company_name": c.name}
                for c, o in self._s.execute(stmt)]

    def org_members(self, org_id: uuid.UUID) -> List[dict]:
        rows = self._s.execute(
            select(m.Membership, m.User)
            .join(m.User, m.User.id == m.Membership.user_id)
            .where(m.Membership.org_id == org_id)
            .order_by(m.User.email, m.Membership.role, m.Membership.id))
        return [{"user_id": str(u.id), "email": u.email, "name": u.name,
                 "user_status": u.status, "role": x.role,
                 "company_id": _id(x.company_id),
                 "membership_status": x.status} for x, u in rows]

    def list_users(self, *, q: Optional[str], status: Optional[str],
                   limit: int, offset: int) -> Tuple[List[dict], int]:
        where = []
        if q:
            where.append(or_(_contains(m.User.email, q),
                             _contains(m.User.name, q)))
        if status == user_status.SUSPENDED:
            where.append(m.User.status.in_(user_status.BLOCKED))
        elif status:
            where.append(m.User.status == status)
        rows = self._s.execute(
            _user_select().where(*where).order_by(m.User.email)
            .limit(limit).offset(offset))
        return [_user_row(r) for r in rows], self._count(m.User, *where)

    def user_summary(self, user_id: uuid.UUID) -> Optional[dict]:
        row = self._s.execute(
            _user_select().where(m.User.id == user_id)).first()
        return None if row is None else _user_row(row)

    def user_memberships(self, user_id: uuid.UUID) -> List[dict]:
        rows = self._s.execute(
            select(m.Membership, m.Organization, m.Company.name)
            .join(m.Organization, m.Organization.id == m.Membership.org_id)
            .outerjoin(m.Company, m.Company.id == m.Membership.company_id)
            .where(m.Membership.user_id == user_id)
            .order_by(m.Organization.name, m.Company.name.nulls_first(),
                      m.Membership.role, m.Membership.id))
        return [{"org_id": str(o.id), "org_name": o.name,
                 "org_status": o.status, "role": x.role,
                 "company_id": _id(x.company_id), "company_name": company,
                 "status": x.status} for x, o, company in rows]
