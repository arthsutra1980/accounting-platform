"""Suspension of users and organizations (plan 0023 AC2/AC3, ADR-0046).

Pure service logic over the ports: what counts as suspended and what a
suspended person is told.
"""
from __future__ import annotations

SUSPENDED = "suspended"
# ``disabled`` is older and is treated exactly like ``suspended``
BLOCKED_USER_STATUSES = (SUSPENDED, "disabled")

USER_CODE = "account_suspended"
ORG_CODE = "org_suspended"
USER_MESSAGE = "Your access has been suspended. Contact support."


def org_message(org_name: str) -> str:
    return f"Access to {org_name} has been suspended. Contact support."


def is_user_blocked(user) -> bool:
    return user.status in BLOCKED_USER_STATUSES


def is_org_suspended(org) -> bool:
    return org is not None and org.status == SUSPENDED
