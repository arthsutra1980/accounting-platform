"""Shared helpers for the plan 0023 tests: signed-in people and direct,
committed changes to the identity plane."""
from __future__ import annotations

from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory
from app.ports.identity_provider import ExternalIdentity


@contextmanager
def committed(engine):
    """A session whose work is committed, as a request's would be."""
    with make_session_factory(engine)() as s, s.begin():
        yield s


def new_client(client):
    return TestClient(client.app, follow_redirects=False)


def sign_in(client, email, sub=None):
    """Run the OAuth round trip as ``email``; returns the callback response."""
    idp = _idp(client)
    idp.identity = ExternalIdentity(google_sub=sub or f"g-{email}",
                                    email=email, name=email.split("@")[0],
                                    email_verified=True)
    client.get("/api/v1/auth/login")
    return client.get("/api/v1/auth/callback",
                      params={"code": "c", "state": idp.state})


def _idp(client):
    from app import deps
    return client.app.dependency_overrides[deps.get_identity_provider]()


def person(client, email):
    """A new client signed in as ``email`` (returns client, user id)."""
    c = new_client(client)
    assert sign_in(c, email).status_code == 307
    return c, c.get("/api/v1/auth/me").json()["user"]["id"]


def make_org(engine, name, *members, role="org_admin"):
    """An org with one company; ``members`` are user ids. Returns ids as str."""
    with committed(engine) as s:
        org = repo.SqlOrgRepo(s).create(name=name)
        company = repo.SqlCompanyRepo(s).create(
            org.id, {"name": f"{name} Co", "state_code": "27"})
        for user_id in members:
            repo.SqlMembershipRepo(s).create(
                user_id=user_id, org_id=org.id, company_id=None, role=role)
        return str(org.id), str(company.id)
