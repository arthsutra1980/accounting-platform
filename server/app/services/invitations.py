"""Invitation service: issue, resend, and accept worker invites (ADR-0017).

Pure service over the repository ports. The single-use token is returned to the
caller once (to build the email link) and only its SHA-256 hash is persisted
(``token_hash``). Acceptance matches on the Google-**verified** email (ADR-0015);
the token identifies the invite in the explicit accept flow (B3.4).

Flows:
  - ``generate_invitation`` (B3.3): invited user + invited memberships + invitation.
  - ``resend_invitation`` (B3.3): rotate the token/expiry (old link dies).
  - ``accept_invitation_by_token`` (B3.4): the invite-link accept, with the
    documented edge cases (mismatch / expired / used / revoked).
  - ``accept_invitations_for_user`` (B2.3 callback): activate any pending invites
    for the verified email on sign-in.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from app.ports.dto import Invitation, User
from app.ports.invitation_repo import InvitationRepo
from app.ports.membership_repo import MembershipRepo
from app.ports.user_repo import UserRepo
from app.services.authz import UNASSIGNABLE_ROLES

DEFAULT_TTL_DAYS = 7


class InvitationError(Exception):
    """A business-rule failure during invite accept. ``code`` is machine-readable
    (``mismatch`` | ``expired`` | ``used`` | ``revoked`` | ``invalid`` |
    ``duplicate`` | ``role_not_assignable``); ``expected_email`` is set on a mismatch."""

    def __init__(self, code: str, message: str,
                 expected_email: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.expected_email = expected_email


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _is_expired(inv: Invitation) -> bool:
    exp = inv.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return exp < _now()


def _ensure_invited_memberships(memberships: MembershipRepo, *,
                                user_id: uuid.UUID, org_id: uuid.UUID,
                                grants: list) -> None:
    """Create an invited membership per grant, skipping ones that already exist
    (the unique (user,org,company,role) index would otherwise clash)."""
    existing = {(mm.company_id, mm.role)
                for mm in memberships.list_for_user_in_org(user_id, org_id)}
    for g in grants:
        company_id = g.get("company_id")
        company_uuid = (uuid.UUID(company_id)
                        if isinstance(company_id, str) and company_id else company_id)
        key = (company_uuid, g["role"])
        if key in existing:
            continue
        memberships.create(user_id=user_id, org_id=org_id,
                           company_id=company_uuid, role=g["role"],
                           status="invited")


def generate_invitation(invitations: InvitationRepo, users: UserRepo,
                        memberships: MembershipRepo, *, org_id: uuid.UUID,
                        email: str, grants: list,
                        invited_by: Optional[uuid.UUID],
                        ttl_days: int = DEFAULT_TTL_DAYS
                        ) -> Tuple[Invitation, str]:
    """Issue an invitation. Returns (invitation, raw_token). Rejects a duplicate
    pending invite for the same (org, email)."""
    email = email.strip().lower()
    if not grants:
        raise InvitationError("invalid", "An invitation needs at least one role.")
    if any(g["role"] in UNASSIGNABLE_ROLES for g in grants):
        raise InvitationError("role_not_assignable",
                              "That role cannot be assigned.")
    if invitations.find_pending(org_id, email) is not None:
        raise InvitationError(
            "duplicate", f"{email} already has a pending invitation to this org.")
    user = users.get_by_email(email) or users.create(email=email, status="invited")
    _ensure_invited_memberships(memberships, user_id=user.id, org_id=org_id,
                                grants=grants)
    token = secrets.token_urlsafe(32)
    inv = invitations.create(
        org_id=org_id, email=email, grants=grants, token_hash=_hash_token(token),
        expires_at=_now() + timedelta(days=ttl_days), invited_by=invited_by)
    return inv, token


def resend_invitation(invitations: InvitationRepo, *, invitation_id: uuid.UUID,
                      ttl_days: int = DEFAULT_TTL_DAYS) -> Tuple[Invitation, str]:
    """Regenerate the token + expiry (the previous link stops working)."""
    token = secrets.token_urlsafe(32)
    inv = invitations.rotate_token(
        invitation_id, token_hash=_hash_token(token),
        expires_at=_now() + timedelta(days=ttl_days))
    return inv, token


def accept_invitation_by_token(invitations: InvitationRepo, users: UserRepo,
                               memberships: MembershipRepo, *, token: str,
                               email: str) -> Invitation:
    """Accept an invite from its link token, for the signed-in verified email.

    Edge cases (ADR-0017): invalid token, already used, revoked, expired, and
    email mismatch each raise ``InvitationError`` with a distinct code.
    """
    email = email.strip().lower()
    inv = invitations.get_by_token_hash(_hash_token(token))
    if inv is None:
        raise InvitationError("invalid", "This invitation link is not valid.")
    if inv.status == "accepted":
        raise InvitationError("used", "This invitation has already been used.")
    if inv.status == "revoked":
        raise InvitationError("revoked", "This invitation was revoked.")
    if _is_expired(inv) or inv.status == "expired":
        if inv.status != "expired":
            invitations.set_status(inv.id, "expired")
        raise InvitationError("expired", "This invitation has expired.")
    if inv.email != email:
        raise InvitationError(
            "mismatch",
            f"This invitation was sent to {inv.email}, not {email}.",
            expected_email=inv.email)

    user = users.get_by_email(email)
    if user is None:
        user = users.create(email=email, status="active")
    memberships.activate_for_user_in_org(user.id, inv.org_id)
    return invitations.set_status(inv.id, "accepted")


def accept_invitations_for_user(invitations: InvitationRepo,
                                memberships: MembershipRepo, *, user: User,
                                email: str) -> List[Invitation]:
    """On sign-in, activate any pending invites for this verified email
    (ADR-0015 "email-matched → active"). Expired ones are marked expired, not
    activated. Returns the invitations that were accepted."""
    accepted: List[Invitation] = []
    for inv in invitations.list_by_email(email, status="pending"):
        if _is_expired(inv):
            invitations.set_status(inv.id, "expired")
            continue
        memberships.activate_for_user_in_org(user.id, inv.org_id)
        invitations.set_status(inv.id, "accepted")
        accepted.append(inv)
    return accepted
