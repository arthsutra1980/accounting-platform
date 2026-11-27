# ADR-0019: Adopt `/api/v1` API versioning

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

## Context
`architecture.md`/design already declared **versioned APIs** a non-negotiable, but the shipped auth +
onboarding code mounted every router flat under `/api`. Close the gap before any external consumer
exists, while the surface is still small (6 routers).

## Decision
1. **All HTTP API routes carry a version prefix: `/api/v1/...`.** Briefly weighed as "defer" (the
   client is co-deployed and we control both sides), but adopted now because the change is cheapest
   while the surface is small and it sets the convention early.
2. **Backend:** each `APIRouter` prefix moves under `/api/v1` — `auth` → `/api/v1/auth`,
   `session` → `/api/v1/session`, `export` → `/api/v1/export`, and the bare-`/api` routers
   (`orgs`, `invitations`, `documents`) → `/api/v1`. The accept endpoint becomes
   `POST /api/v1/invitations/accept`. The unversioned liveness probe `GET /api/health` is left as-is
   (ops/infra convention — health checks are not part of the versioned API surface).
3. **Frontend:** the API base / fetch paths move to `/api/v1/...` in lockstep, or every call 404s.
   Backend + frontend must land together.
4. **Scope:** path (URL-prefix) versioning only — no content-negotiation / header versioning, no
   parallel `v2` surface. `v2` is introduced only when a breaking change must coexist with `v1`.
5. **The user-facing page path is NOT versioned** — it is a Next.js route, not an API. (Separately,
   the invite email link was corrected `/invitations/accept` → `/invite/accept` to match the actual
   page; that is a bug fix committed just ahead of this change.)

The Google OAuth **Authorized redirect URI** moves with it: the backend callback is now
`…/api/v1/auth/callback`, so the Google Cloud console entry (and `OAUTH_REDIRECT_URI`) must be
updated to match or sign-in fails with `redirect_uri_mismatch`.

## Reasons
- Design already declared versioned APIs non-negotiable; the code had drifted — close the gap
  explicitly rather than silently.
- Doing it now is a near-trivial prefix move across 6 routers; doing it after an external/mobile
  consumer exists would be a coordinated breaking change.

## Alternatives considered
- **Defer versioning** — rejected: the cost only grows once a second consumer exists.
- **Header/content-negotiation versioning** — rejected: heavier and unnecessary for a URL-addressable
  REST surface at this stage.

## Consequences
- Every client call and the OAuth redirect URI use `/api/v1`. `GET /api/health` stays unversioned.
  A future breaking change introduces `/api/v2` alongside `v1` rather than mutating it.
