# ADR-0015: Authentication & identity — Google OAuth, invite onboarding, Redis sessions

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-25
- **Supersedes:** ADR-0008
- **Superseded by:** —

## Context
Phase-0 used a hardcoded auth stub (ADR-0008). Real multi-tenant auth is a Phase-1 prerequisite — the
identity/tenancy foundation every module (and RLS) needs.

## Decision
1. **Google OAuth 2.0 is the only sign-in method** (Authorization Code + PKCE, backend-mediated).
   Google is the identity provider only; the platform keeps its own `users` (Google `sub` + verified
   email, **no passwords**), roles and tenancy. Behind an `IdentityProvider` port in `server/`.
2. **Invite-based worker onboarding:** an admin creates a user by **email + role/company grants** →
   `invited` user; the system emails a tokenised link; the worker signs in with Google (email-matched,
   verified) → `active`. A Google sign-in with no matching invite can create a new Organization
   (self-serve Org Admin).
3. **Revoke** soft-deactivates the membership → the server session is destroyed immediately and the
   next request fails authz. Records are retained (audit trail).
4. **Sessions are server-side, in Redis** — an opaque id in an httpOnly/Secure/SameSite cookie, NOT a
   JWT — carrying user id, active org and **active company** (per-session; replaces Phase-0's
   process-global active client). Chosen because admin-revoke must be immediate.
5. **New seam:** an `EmailSender` port for invitations.

## Reasons
- Google OAuth removes password storage/reset/breach surface — material for a financial platform.
- Invite + Google-bind gives admins user management without handling secrets.
- Redis server-sessions satisfy the immediate-revoke requirement; JWTs can't revoke mid-life without
  extra machinery.

## Alternatives considered
- Email+password (admin-issued) — rejected: contradicts Google-only, adds surface.
- JWT access/refresh — rejected as primary: revocation latency.
- Separate auth service — rejected (P6): a module behind a port suffices at this scale.

## Consequences
- The identity model is provider-agnostic, so a second OIDC provider / email-password can be added
  behind the same port later. Implemented in plan 0002, phases B2–B3.
