"""Invite acceptance endpoint (B3.4).

The invite link lands the worker on the frontend, which (after Google sign-in)
posts the token here. Acceptance matches the invite's email against the signed-in
user's Google-verified email and activates the invited memberships. Each edge
case maps to a distinct status + machine-readable ``code`` so the UI can show the
right message (ADR-0017).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import (get_invitation_repo, get_membership_repo, get_org_repo,
                      get_session_store, get_user_repo)
from app.services import suspension
from app.services.invitations import (InvitationError,
                                      accept_invitation_by_token)

from .schemas import AcceptInviteIn
from .security import get_current_session, get_current_user

router = APIRouter(prefix="/api/v1", tags=["invitations"])

# InvitationError.code → HTTP status
_STATUS = {
    "invalid": status.HTTP_404_NOT_FOUND,
    "used": status.HTTP_409_CONFLICT,
    "revoked": status.HTTP_409_CONFLICT,
    "expired": status.HTTP_410_GONE,
    "mismatch": status.HTTP_409_CONFLICT,
}


@router.post("/invitations/accept")
def accept_invitation(body: AcceptInviteIn,
                      session=Depends(get_current_session),
                      user=Depends(get_current_user),
                      invitations=Depends(get_invitation_repo),
                      users=Depends(get_user_repo),
                      memberships=Depends(get_membership_repo),
                      orgs=Depends(get_org_repo),
                      store=Depends(get_session_store)):
    try:
        inv = accept_invitation_by_token(
            invitations, users, memberships, token=body.token, email=user.email)
    except InvitationError as exc:
        detail = {"code": exc.code, "message": str(exc)}
        if exc.expected_email:
            detail["expected_email"] = exc.expected_email
        raise HTTPException(_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST),
                            detail) from exc

    # Offer-switch: if the user had no active org, drop them into the new one.
    switched = False
    # never into a suspended org: the gate would end the session next request
    if (session.active_org_id is None
            and not suspension.is_org_suspended(orgs.get(inv.org_id))):
        store.set_active(session.session_id, active_org_id=inv.org_id,
                         active_company_id=None)
        switched = True
    return {"ok": True, "org_id": str(inv.org_id),
            "switched_active_org": switched}
