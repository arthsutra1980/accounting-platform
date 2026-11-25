"""One-time seed: port the Phase-0 single client into an org + company (B1.8).

ADR-0013 retires the SQLite ``clients`` store; ADR-0016 replaces a "client" with
a Company under an Organization. To keep an existing single-client deployment
working with no data entry, on first run (no organizations yet) we create one
Organization holding one Company populated from the legacy ``CompanyConfig``
seed (the same ``COMPANY_*`` env the SQLite seed used). This runs on the
identity plane (no RLS), as a privileged startup path.

Idempotent: it does nothing once any organization exists, so real onboarding
(ADR-0017) takes over from there.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.config import CompanyConfig
from app.ports.company_repo import CompanyRepo
from app.ports.org_repo import OrgRepo

from . import models as m


def ensure_seed_org_company(session: Session, orgs: OrgRepo,
                            companies: CompanyRepo) -> None:
    """Create the default org + company from the legacy seed, if none exists."""
    if session.scalar(select(func.count()).select_from(m.Organization)):
        return
    seed = CompanyConfig()
    org = orgs.create(name=seed.name or "My Organization", org_type="business")
    companies.create(org.id, {
        "name": seed.name,
        "gstin": seed.gstin,
        "state_code": seed.state_code,
        "pan": seed.pan,
        "registration_type": seed.registration_type,
        "address": seed.address,
        "pincode": seed.pincode,
        "stock_enabled": seed.stock_enabled,
    })
