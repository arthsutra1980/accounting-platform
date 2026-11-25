"""Edge cases for accept_invitation_by_token (B3.4), at the service level."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.persistence import repositories as repo
from app.services import invitations as inv_svc


def _setup(db):
    orgs, users, mems = (repo.SqlOrgRepo(db), repo.SqlUserRepo(db),
                         repo.SqlMembershipRepo(db))
    invs = repo.SqlInvitationRepo(db)
    org = orgs.create(name="Org")
    admin = users.create(email="admin@x.com")
    return invs, users, mems, org, admin


def _invite(db, invs, users, mems, org, admin, email="w@x.com"):
    inv, token = inv_svc.generate_invitation(
        invs, users, mems, org_id=org.id, email=email,
        grants=[{"company_id": None, "role": "accountant"}], invited_by=admin.id)
    return inv, token


def test_happy_path_activates_membership(db):
    invs, users, mems, org, admin = _setup(db)
    inv, token = _invite(db, invs, users, mems, org, admin)
    inv_svc.accept_invitation_by_token(invs, users, mems, token=token,
                                       email="w@x.com")
    worker = users.get_by_email("w@x.com")
    assert all(m.status == "active"
               for m in mems.list_for_user_in_org(worker.id, org.id))
    assert invs.get(inv.id).status == "accepted"


def test_invalid_token(db):
    invs, users, mems, org, admin = _setup(db)
    with pytest.raises(inv_svc.InvitationError) as e:
        inv_svc.accept_invitation_by_token(invs, users, mems, token="nope",
                                           email="w@x.com")
    assert e.value.code == "invalid"


def test_already_used(db):
    invs, users, mems, org, admin = _setup(db)
    inv, token = _invite(db, invs, users, mems, org, admin)
    inv_svc.accept_invitation_by_token(invs, users, mems, token=token, email="w@x.com")
    with pytest.raises(inv_svc.InvitationError) as e:
        inv_svc.accept_invitation_by_token(invs, users, mems, token=token,
                                           email="w@x.com")
    assert e.value.code == "used"


def test_revoked(db):
    invs, users, mems, org, admin = _setup(db)
    inv, token = _invite(db, invs, users, mems, org, admin)
    invs.set_status(inv.id, "revoked")
    with pytest.raises(inv_svc.InvitationError) as e:
        inv_svc.accept_invitation_by_token(invs, users, mems, token=token,
                                           email="w@x.com")
    assert e.value.code == "revoked"


def test_expired(db):
    invs, users, mems, org, admin = _setup(db)
    inv, token = _invite(db, invs, users, mems, org, admin)
    # force expiry into the past
    invs.rotate_token(inv.id, token_hash=inv.token_hash,
                      expires_at=datetime.now(timezone.utc) - timedelta(days=1))
    with pytest.raises(inv_svc.InvitationError) as e:
        inv_svc.accept_invitation_by_token(invs, users, mems, token=token,
                                           email="w@x.com")
    assert e.value.code == "expired"
    assert invs.get(inv.id).status == "expired"
