"""Plan 0023 BE-A4 — the suspension actions (AC3), fixtures F-A, F-B, F-D and
F-F at the service level."""
from __future__ import annotations

import uuid

import fakeredis
import pytest

from app.adapters.persistence import repositories as repo
from app.adapters.sessions.redis_session_store import RedisSessionStore
from app.services import suspension as svc


@pytest.fixture()
def world(db):
    users, orgs = repo.SqlUserRepo(db), repo.SqlOrgRepo(db)
    mems, audit = repo.SqlMembershipRepo(db), repo.SqlPlatformAuditRepo(db)
    store = RedisSessionStore(fakeredis.FakeStrictRedis(decode_responses=True),
                              ttl_seconds=3600)
    admin = users.create(email="a1@x.com", google_sub="a1")
    users.set_platform_admin(admin.id, True)
    u1 = users.create(email="u1@x.com", google_sub="u1")
    u2 = users.create(email="u2@x.com", google_sub="u2")
    o1, o2 = orgs.create(name="O1"), orgs.create(name="O2")
    for user, org, role in ((u1, o1, "org_admin"), (u2, o1, "org_admin"),
                            (u2, o2, "business_owner")):
        mems.create(user_id=user.id, org_id=org.id, company_id=None, role=role)
    pending = []

    class W:
        actor = svc.Actor(admin.id, admin.email)

        def commit(self):
            while pending:
                pending.pop(0)()

        def args(self, *names):
            all_ = {"users": users, "orgs": orgs, "memberships": mems,
                    "audit": audit, "sessions": store,
                    "on_commit": pending.append}
            return {n: all_[n] for n in names} | {"actor": self.actor}

    w = W()
    w.users, w.orgs, w.mems, w.audit, w.store = users, orgs, mems, audit, store
    w.admin, w.u1, w.u2, w.o1, w.o2 = admin, u1, u2, o1, o2
    return w


_USER_ARGS = ("users", "audit", "sessions", "on_commit")
_ORG_ARGS = ("orgs", "memberships", "audit", "sessions", "on_commit")


def _conflict(code, fn, **kwargs):
    with pytest.raises(svc.SuspensionConflict) as exc:
        fn(**kwargs)
    assert exc.value.code == code


def test_suspend_then_reactivate_user(world):                   # F-A, F-F
    w = world
    w.store.create(user_id=w.u1.id)
    before = w.mems.list_for_user(w.u1.id)
    done = svc.suspend_user(target_id=w.u1.id, reason="  fraud report ",
                            **w.args(*_USER_ARGS))
    assert (done.status, done.suspension_reason, done.suspended_by) == (
        "suspended", "fraud report", w.admin.id)
    assert w.store.list_for_user(w.u1.id)          # only after the commit
    w.commit()
    assert w.store.list_for_user(w.u1.id) == []
    rows, total = w.audit.list()
    assert total == 1
    assert (rows[0].action, rows[0].actor_user_id, rows[0].actor_label,
            rows[0].target_id, rows[0].reason) == (
        "user.suspend", w.admin.id, "a1@x.com", w.u1.id, "fraud report")
    assert rows[0].before_json == {"status": "active"}
    assert rows[0].after_json == {"status": "suspended"}

    back = svc.reactivate_user(target_id=w.u1.id, reason=None,
                               **w.args("users", "audit"))
    assert (back.status, back.suspension_reason, back.suspended_at) == (
        "active", None, None)
    assert w.mems.list_for_user(w.u1.id) == before
    assert w.audit.list(action="user.reactivate")[1] == 1


def test_a_never_bound_user_reactivates_to_invited(world):
    w = world
    u = w.users.create(email="i@x.com", status="invited")
    svc.suspend_user(target_id=u.id, reason="fraud report",
                     **w.args(*_USER_ARGS))
    assert svc.reactivate_user(target_id=u.id, reason="",
                               **w.args("users", "audit")).status == "invited"


def test_guards(world):                                              # F-D
    w = world
    a2 = w.users.create(email="a2@x.com")
    w.users.set_platform_admin(a2.id, True)
    for code, target in (("cannot_suspend_self", w.admin.id),
                         ("target_is_platform_admin", a2.id)):
        _conflict(code, svc.suspend_user, target_id=target,
                  reason="fraud report", **w.args(*_USER_ARGS))
    _conflict("not_suspended", svc.reactivate_user, target_id=w.u1.id,
              reason=None, **w.args("users", "audit"))
    _conflict("not_suspended", svc.reactivate_org, target_id=w.o1.id,
              reason=None, **w.args("orgs", "audit"))
    w.users.set_status(w.u1.id, "disabled")
    _conflict("already_suspended", svc.suspend_user, target_id=w.u1.id,
              reason="fraud report", **w.args(*_USER_ARGS))
    svc.suspend_org(target_id=w.o1.id, reason="unpaid bill",
                    **w.args(*_ORG_ARGS))
    _conflict("already_suspended", svc.suspend_org, target_id=w.o1.id,
              reason="unpaid bill", **w.args(*_ORG_ARGS))
    with pytest.raises(svc.TargetNotFound):
        svc.suspend_user(target_id=uuid.uuid4(), reason="fraud report",
                         **w.args(*_USER_ARGS))
    with pytest.raises(svc.TargetNotFound):
        svc.reactivate_org(target_id=uuid.uuid4(), reason=None,
                           **w.args("orgs", "audit"))


@pytest.mark.parametrize("reason", [None, "", "    ", " abcd ", "x" * 501])
def test_suspend_needs_a_reason(world, reason):
    w = world
    with pytest.raises(svc.InvalidReason):
        svc.suspend_user(target_id=w.u1.id, reason=reason,
                         **w.args(*_USER_ARGS))
    with pytest.raises(svc.InvalidReason):
        svc.suspend_org(target_id=w.o1.id, reason=reason,
                        **w.args(*_ORG_ARGS))
    assert w.audit.list()[1] == 0
    assert w.users.get(w.u1.id).status == "active"


def test_suspend_org_signs_out_every_member(world):                  # F-B
    w = world
    w.store.create(user_id=w.u1.id, active_org_id=w.o1.id)
    w.store.create(user_id=w.u2.id, active_org_id=w.o2.id)   # elsewhere
    bystander = w.store.create(user_id=w.admin.id)
    done = svc.suspend_org(target_id=w.o1.id, reason="unpaid bill",
                           **w.args(*_ORG_ARGS))
    assert done.status == "suspended"
    w.commit()
    assert w.store.list_for_user(w.u1.id) == []
    assert w.store.list_for_user(w.u2.id) == []
    assert w.store.get(bystander.session_id) is not None
    assert w.users.get(w.u1.id).status == "active"       # users untouched
    row = w.audit.list(action="org.suspend")[0][0]
    assert row.after_json == {"status": "suspended", "members_signed_out": 2}

    back = svc.reactivate_org(target_id=w.o1.id, reason="paid",
                              **w.args("orgs", "audit"))
    assert (back.status, back.suspension_reason) == ("active", None)
    assert w.audit.list(action="org.reactivate")[0][0].reason == "paid"


def test_end_sessions(world):
    w = world
    w.store.create(user_id=w.u1.id)
    w.store.create(user_id=w.u1.id)
    assert svc.end_user_sessions(target_id=w.u1.id,
                                 **w.args(*_USER_ARGS)) == 2
    w.commit()
    assert w.store.list_for_user(w.u1.id) == []
    assert w.audit.list()[0][0].after_json == {"sessions": 2}
