# ADR-0017: User onboarding flows + global identity

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-25
- **Supersedes:** —
- **Superseded by:** —

## Context
Refines the session model (ADR-0015) and identity model (ADR-0016) into concrete onboarding flows.

## Decision
**Identity shape.** One global `users` row per person (Google `sub` + verified email); a person may
hold memberships in **multiple organizations**. The session carries **`active_org_id` +
`active_company_id`** (both switchable → org-switcher + company-switcher); RLS context derives from
them. A `memberships` row is org-scoped (`company_id = NULL`) or per-company.

**Onboarding flows.**
1. **Org Admin self-serve:** Google sign-in with no matching invite → create Organization → create
   first Company (minimal identity: legal name, GSTIN→state, PAN, FY start) → creator gets an
   org-scoped Admin membership. Any logged-in user may create another org.
2. **Worker invite:** admin creates by **email + role(s) + company grants** → a `user_invitations`
   row + `invited` memberships → a tokenised, single-use link (**token hashed at rest**, ~7-day
   expiry). Worker signs in with Google; the verified email must match → memberships flip to `active`.
3. **Management:** reassign roles/companies anytime (effective next request); **revoke =
   soft-deactivate** (instant session kill, records retained); re-invite re-activates.
4. **Platform Admin** is provisioned out-of-band.

**Onboarding depth (minimal).** Capture only org + company identity; ledgers/opening balances/masters
are done later in the Masters module, keeping this unit decoupled from the engine (Module 6).

**Edge cases:** email mismatch (reject, name the expected email) · expired/used invite · revoked
before accept · re-invite regenerates the token · duplicate pending invite in one org (reject) ·
accepting while logged into a different org (add membership, offer switch).

## Reasons
- Global identity enables cross-firm reuse and avoids a painful later migration; the cost is an
  active-org in the session + an org-switcher.
- Minimal onboarding keeps the unit shippable before the accounting engine exists.

## Alternatives considered
- Org-scoped users (no cross-org identity) — rejected: expensive migration later.

## Consequences
- Adds `user_invitations`; a future `subscriptions` hook attaches to the org. Implemented in plan
  0002, phases B2–B3.
