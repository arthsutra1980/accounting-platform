"""DTO → JSON-dict serializers shared by the API routers."""
from __future__ import annotations

from app.ports import dto


def user_dict(u: dto.User) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name, "status": u.status}


def org_dict(o: dto.Org) -> dict:
    return {"id": str(o.id), "name": o.name, "org_type": o.org_type,
            "pan": o.pan, "address": o.address}


def company_dict(c: dto.Company) -> dict:
    return {"id": str(c.id), "org_id": str(c.org_id), "name": c.name,
            "gstin": c.gstin, "state_code": c.state_code, "pan": c.pan,
            "registration_type": c.registration_type, "address": c.address,
            "pincode": c.pincode, "stock_enabled": c.stock_enabled,
            "fy_start": c.fy_start.isoformat() if c.fy_start else None}


def membership_dict(m: dto.Membership) -> dict:
    return {"id": str(m.id), "user_id": str(m.user_id), "org_id": str(m.org_id),
            "company_id": None if m.company_id is None else str(m.company_id),
            "role": m.role, "status": m.status}


def invitation_dict(i: dto.Invitation) -> dict:
    """Invitation without the token (never returned)."""
    return {"id": str(i.id), "org_id": str(i.org_id), "email": i.email,
            "grants": i.grants, "status": i.status,
            "expires_at": i.expires_at.isoformat(),
            "invited_by": None if i.invited_by is None else str(i.invited_by)}
