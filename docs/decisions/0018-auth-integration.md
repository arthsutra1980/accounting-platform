# ADR-0018: Auth integration architecture — two planes, email adapters, document persistence

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-25
- **Supersedes:** —
- **Superseded by:** —

## Context
Consolidates the integration architecture for ADR-0015/0016/0017 and resolves the RLS bootstrap
problem: you cannot tenant-RLS the very tables that *define* tenancy.

## Decision
1. **Two data planes.**
   - **Identity plane** (`users`, `organizations`, `companies`, `memberships`, `user_invitations`) —
     enforced by **application logic**. Onboarding writes it via a privileged service path.
   - **Tenant-data plane** (business data; today `documents`, later vouchers/ledgers/…) — every row
     carries `org_id` + `company_id`; enforced by **Postgres RLS** scoped to the active org + company.
2. **Request pipeline:** cookie → Redis session (user + active org + active company) → tenant-context
   (`SET LOCAL`-style GUCs on the request txn, via `set_config`) → authz dependency (role/permission
   per active company) → services → ports. Identity-plane routes run outside tenant RLS under app
   checks.
3. **Ports/adapters, all built now:** `IdentityProvider`=GoogleOAuth (Auth Code + PKCE),
   `SessionStore`=Redis, identity repos = SQLAlchemy, `EmailSender` = **two adapters**
   `LogEmailSender` (dev/test) + `ResendEmailSender` (prod), env-selected `EMAIL_PROVIDER=log|resend`.
4. **Email provider = Resend** (`RESEND_API_KEY` + verified sender); dev logs only. Swappable, not
   tied to any cloud vendor.
5. **Invoice path made multi-tenant:** each upload + its extraction result persists as a
   company-scoped **`documents`** row under RLS (the first tenant-data table; seed for Module 3). The
   extraction pipeline is unchanged (P5); the process-global active company is replaced by a
   request-scoped value.
6. **Frontend scope:** restyle shell/design-system to the approved mockup + org/company switchers;
   build only backend-backed screens (Login, Onboarding, Users & access, Document inbox). Unsupported
   nav is hidden until its backend ships.

## Reasons
- The two-plane split is the standard way to combine self-serve onboarding with RLS multi-tenancy.
- Building both email adapters now makes dev↔prod a config switch and keeps the port honest.
- A minimal `documents` row is the smallest change that makes the one existing feature tenant-safe.

## Consequences
- Codebase docs: `docs/auth-architecture.md` (prose) + `docs/diagrams/auth-flow.md` (Mermaid). FORCE
  RLS is used so the app's own (owner) role is subject to the policies. Implemented in plan 0002,
  phases B1–B5.
