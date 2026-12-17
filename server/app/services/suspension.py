"""Suspension of users and organizations (plan 0023 AC2/AC3, ADR-0046).

Pure service logic over the ports: what counts as suspended, what a suspended
person is told, and the platform-admin actions themselves.

Every action writes its status change and its audit row on the caller's one
transaction; sessions are destroyed through ``on_commit``, only after it has
committed. No data is deleted: memberships and books stay as they are.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable, Optional

from app.ports.dto import Org, User
from app.ports.membership_repo import MembershipRepo
from app.ports.org_repo import OrgRepo
from app.ports.platform_audit_repo import PlatformAuditRepo
from app.ports.session_store import SessionStore
from app.ports.user_repo import UserRepo

from app.domain.user_status import BLOCKED as BLOCKED_USER_STATUSES
from app.domain.user_status import SUSPENDED

USER_CODE = "account_suspended"
ORG_CODE = "org_suspended"
USER_MESSAGE = "Your access has been suspended. Contact support."


def org_message(org_name: str) -> str:
    return f"Access to {org_name} has been suspended. Contact support."


def is_user_blocked(user) -> bool:
    return user.status in BLOCKED_USER_STATUSES


def is_org_suspended(org) -> bool:
    return org is not None and org.status == SUSPENDED


REASON_MIN, REASON_MAX = 5, 500
OnCommit = Callable[[Callable[[], None]], None]


@dataclass(frozen=True)
class Actor:
    user_id: Optional[uuid.UUID]                    # None = the CLI
    label: str                                      # "cli" or the email


class TargetNotFound(Exception):
    """No such user or organization."""


class InvalidReason(Exception):
    """The reason is missing, too short or too long."""


class SuspensionConflict(Exception):
    """A guard refused the action; ``code`` is machine-readable."""

    MESSAGES = {
        "cannot_suspend_self": "You cannot suspend yourself.",
        "target_is_platform_admin":
            "Revoke this person's platform admin access first.",
        "already_suspended": "Already suspended.",
        "not_suspended": "Not suspended.",
    }

    def __init__(self, code: str) -> None:
        super().__init__(self.MESSAGES[code])
        self.code = code


def _required_reason(reason: Optional[str]) -> str:
    text = (reason or "").strip()
    if not REASON_MIN <= len(text) <= REASON_MAX:
        raise InvalidReason(f"Give a reason of {REASON_MIN} to {REASON_MAX} "
                            f"characters.")
    return text


def _optional_reason(reason: Optional[str]) -> Optional[str]:
    text = (reason or "").strip()
    if len(text) > REASON_MAX:
        raise InvalidReason(f"Keep the reason within {REASON_MAX} characters.")
    return text or None


def _user(users: UserRepo, user_id: uuid.UUID) -> User:
    user = users.get(user_id)
    if user is None:
        raise TargetNotFound("User not found")
    return user


def _org(orgs: OrgRepo, org_id: uuid.UUID) -> Org:
    org = orgs.get(org_id)
    if org is None:
        raise TargetNotFound("Organization not found")
    return org


def suspend_user(*, users: UserRepo, audit: PlatformAuditRepo,
                 sessions: SessionStore, on_commit: OnCommit,
                 target_id: uuid.UUID, reason: Optional[str],
                 actor: Actor) -> User:
    """Block one person in every org they belong to, and sign them out."""
    user = _user(users, target_id)
    if user.id == actor.user_id:
        raise SuspensionConflict("cannot_suspend_self")
    if user.is_platform_admin:
        raise SuspensionConflict("target_is_platform_admin")
    if is_user_blocked(user):
        raise SuspensionConflict("already_suspended")
    text = _required_reason(reason)
    done = users.suspend(user.id, by=actor.user_id, reason=text)
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="user.suspend", target_type="user", target_id=user.id,
                 reason=text, before={"status": user.status},
                 after={"status": done.status})
    on_commit(lambda: sessions.destroy_all_for_user(user.id))
    return done


def reactivate_user(*, users: UserRepo, audit: PlatformAuditRepo,
                    target_id: uuid.UUID, reason: Optional[str],
                    actor: Actor) -> User:
    user = _user(users, target_id)
    if not is_user_blocked(user):
        raise SuspensionConflict("not_suspended")
    text = _optional_reason(reason)
    # never signed in yet: back to waiting for that first sign-in
    done = users.reactivate(
        user.id, status="active" if user.google_sub else "invited")
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="user.reactivate", target_type="user",
                 target_id=user.id, reason=text,
                 before={"status": user.status},
                 after={"status": done.status})
    return done


def end_user_sessions(*, users: UserRepo, audit: PlatformAuditRepo,
                      sessions: SessionStore, on_commit: OnCommit,
                      target_id: uuid.UUID, actor: Actor) -> int:
    """Sign a person out everywhere. Returns how many sessions they had."""
    user = _user(users, target_id)
    count = len(sessions.list_for_user(user.id))
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="user.end_sessions", target_type="user",
                 target_id=user.id, after={"sessions": count})
    on_commit(lambda: sessions.destroy_all_for_user(user.id))
    return count


def suspend_org(*, orgs: OrgRepo, memberships: MembershipRepo,
                audit: PlatformAuditRepo, sessions: SessionStore,
                on_commit: OnCommit, target_id: uuid.UUID,
                reason: Optional[str], actor: Actor) -> Org:
    """Block a whole org: everyone with a membership in it is signed out, even
    if they have other orgs (they sign in again and land in one of those)."""
    org = _org(orgs, target_id)
    if is_org_suspended(org):
        raise SuspensionConflict("already_suspended")
    text = _required_reason(reason)
    members = {m.user_id for m in memberships.list_for_org(org.id)}
    done = orgs.suspend(org.id, by=actor.user_id, reason=text)
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="org.suspend", target_type="org", target_id=org.id,
                 reason=text, before={"status": org.status},
                 after={"status": done.status,
                        "members_signed_out": len(members)})

    def _sign_out() -> None:
        for user_id in members:
            sessions.destroy_all_for_user(user_id)

    on_commit(_sign_out)
    return done


def reactivate_org(*, orgs: OrgRepo, audit: PlatformAuditRepo,
                   target_id: uuid.UUID, reason: Optional[str],
                   actor: Actor) -> Org:
    org = _org(orgs, target_id)
    if not is_org_suspended(org):
        raise SuspensionConflict("not_suspended")
    text = _optional_reason(reason)
    done = orgs.reactivate(org.id)
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="org.reactivate", target_type="org", target_id=org.id,
                 reason=text, before={"status": org.status},
                 after={"status": done.status})
    return done
