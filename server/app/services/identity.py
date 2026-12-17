"""Identity resolution: map a verified external identity to our user, and pick
the session's initial active context (ADR-0015/0017).

Pure service logic over the repository ports — no ORM, no HTTP. Reused by the
OAuth callback (B2.3) and by invite acceptance (B3.4).
"""
from __future__ import annotations

import uuid
from typing import Collection, List, Optional, Tuple

from app.ports.dto import Membership, User
from app.ports.identity_provider import ExternalIdentity
from app.ports.user_repo import UserRepo


def upsert_user_from_identity(users: UserRepo, identity: ExternalIdentity) -> User:
    """Find-or-create the global user for a verified Google identity.

    - Known ``google_sub`` → that user (name refreshed if newly provided).
    - Else a user invited by this email exists → bind the Google identity to it
      and activate (the invite-accept binding).
    - Else a brand-new self-serve user → create it, active.
    """
    existing = users.get_by_google_sub(identity.google_sub)
    if existing is not None:
        return existing
    by_email = users.get_by_email(identity.email)
    if by_email is not None:
        return users.bind_google(by_email.id, google_sub=identity.google_sub,
                                 name=identity.name or by_email.name)
    return users.create(email=identity.email, google_sub=identity.google_sub,
                        name=identity.name, status="active")


def pick_active_context(memberships: List[Membership],
                        suspended_org_ids: Collection[uuid.UUID] = ()
                        ) -> Tuple[Optional[uuid.UUID], Optional[uuid.UUID]]:
    """Choose the session's initial (active_org_id, active_company_id).

    Prefer an active, company-scoped membership (lands the user straight in a
    company); fall back to an org-scoped admin membership (org set, company left
    for the company-switcher); else no context (a new user who must onboard).
    Memberships in ``suspended_org_ids`` are skipped (plan 0023 AC2).
    """
    active = [m for m in memberships if m.status == "active"
              and m.org_id not in suspended_org_ids]
    for m in active:
        if m.company_id is not None:
            return m.org_id, m.company_id
    if active:
        return active[0].org_id, active[0].company_id
    return None, None
