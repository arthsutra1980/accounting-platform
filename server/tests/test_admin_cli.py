"""Plan 0023 BE-A7 — the admin CLI (AC6) against the local test DB, and the
``platform_admin`` org role no longer being assignable (F-G)."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy.engine import make_url

from _admin_helpers import committed, make_org, person
from app import admin_cli, deps
from app.adapters.persistence import repositories as repo
from conftest import TEST_DATABASE_URL


@pytest.fixture()
def cli(client):
    """``client`` points DATABASE_URL at the test DB and truncates after."""
    assert deps.get_settings().database_url == TEST_DATABASE_URL
    asked = []

    def run(*argv, answer=None):
        def ask(prompt):
            asked.append(prompt)
            if answer is None:
                raise EOFError
            return answer
        return admin_cli.main(list(argv), ask=ask)

    run.asked = asked
    run.db = make_url(TEST_DATABASE_URL).database
    return run


def _user(engine, email, **kwargs):
    with committed(engine) as s:
        return repo.SqlUserRepo(s).create(email=email, **kwargs)


def _admins(engine):
    with committed(engine) as s:
        return [u.email for u in repo.SqlUserRepo(s).list_platform_admins()]


def _audit(engine):
    with committed(engine) as s:
        return [(a.action, a.actor_label, a.actor_user_id)
                for a in repo.SqlPlatformAuditRepo(s).list()[0]]


def test_grant_confirms_the_database_first(cli, engine, capsys):
    _user(engine, "a@x.com", google_sub="a")
    assert cli("grant", "a@x.com", answer="wrong") == 1
    assert cli("grant", "a@x.com") == 1                       # no input at all
    assert _admins(engine) == [] and _audit(engine) == []
    out = capsys.readouterr().out
    assert f"Target database: localhost/{cli.db}" in out
    assert "ledgerapp" not in out                        # no credentials shown

    assert cli("grant", "A@x.com", answer=cli.db) == 0
    assert cli.asked[-1] == "type the db name to confirm: "
    assert _admins(engine) == ["a@x.com"]
    assert _audit(engine) == [("admin.grant", "cli", None)]
    # again: nothing to do, no second row, no prompt
    asked = len(cli.asked)
    assert cli("grant", "a@x.com") == 0
    assert len(cli.asked) == asked and len(_audit(engine)) == 1


@pytest.mark.parametrize("invited", [False, True])
def test_grant_needs_someone_who_signed_in(cli, engine, capsys, invited):
    if invited:
        _user(engine, "nobody@x.com", status="invited")
    assert cli("grant", "nobody@x.com", "--yes") == 1
    assert "user not found — sign in once first" in capsys.readouterr().err
    assert _admins(engine) == []


def test_revoke_guards_the_last_admin(cli, engine, capsys):
    for email in ("a@x.com", "b@x.com"):
        _user(engine, email, google_sub=email)
        assert cli("grant", email, "--yes") == 0
    assert cli.asked == []                                # --yes never asks
    assert cli("revoke", "b@x.com", "--yes") == 0
    assert cli("revoke", "a@x.com", "--yes") == 1
    assert "last platform admin" in capsys.readouterr().err
    assert _admins(engine) == ["a@x.com"]
    assert cli("revoke", "b@x.com", "--yes") == 0          # not an admin: no-op
    assert cli("revoke", "a@x.com", "--force", answer=cli.db) == 0
    assert _admins(engine) == []
    assert [a for a, *_ in _audit(engine)].count("admin.revoke") == 2


def test_list(cli, engine, capsys):
    _user(engine, "a@x.com", google_sub="a", name="Asha")
    cli("grant", "a@x.com", "--yes")
    capsys.readouterr()
    assert cli("list") == 0
    out = capsys.readouterr().out
    assert "Target database:" in out and "a@x.com" in out
    assert "1 platform admin(s)" in out and cli.asked == []


def test_platform_admin_role_is_not_assignable(client, engine):          # F-G
    boss, boss_id = person(client, "boss@x.com")
    org, company = make_org(engine, "O1", uuid.UUID(boss_id))
    boss.post("/api/v1/session/active-org", json={"org_id": org})
    url = f"/api/v1/orgs/{org}/invitations"
    r = boss.post(url, json={"email": "w@x.com", "grants": [
        {"company_id": company, "role": "accountant"},
        {"company_id": None, "role": "platform_admin"}]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "role_not_assignable"
    assert boss.get(url).json()["invitations"] == [] and client.emails == []

    with committed(engine) as s:
        worker = repo.SqlUserRepo(s).create(email="w@x.com")
        mem = repo.SqlMembershipRepo(s).create(
            user_id=worker.id, org_id=uuid.UUID(org), company_id=None,
            role="org_admin")
    r = boss.patch(f"/api/v1/orgs/{org}/users", json={
        "membership_id": str(mem.id), "action": "reassign",
        "role": "platform_admin"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "role_not_assignable"
    with committed(engine) as s:
        assert repo.SqlMembershipRepo(s).get(mem.id).role == "org_admin"
