"""B1.8: the legacy single client ports into exactly one org + company."""
from __future__ import annotations

from sqlalchemy import func, select

from app.adapters.persistence import models as m
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.bootstrap import ensure_seed_org_company
from app.domain.config import CompanyConfig


def _seed(db):
    ensure_seed_org_company(db, repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db))


def test_seed_creates_one_org_and_company(db):
    _seed(db)
    assert db.scalar(select(func.count()).select_from(m.Organization)) == 1
    assert db.scalar(select(func.count()).select_from(m.Company)) == 1
    company = db.scalar(select(m.Company))
    seed = CompanyConfig()
    assert company.name == seed.name
    assert company.gstin == seed.gstin
    assert company.state_code == seed.state_code


def test_seed_is_idempotent(db):
    _seed(db)
    _seed(db)   # second run must not add a second org/company
    assert db.scalar(select(func.count()).select_from(m.Organization)) == 1
    assert db.scalar(select(func.count()).select_from(m.Company)) == 1
