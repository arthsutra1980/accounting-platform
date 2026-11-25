# ADR-0016: Multi-tenant model & RBAC — Org→Companies, per-company role memberships

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-25
- **Supersedes:** —
- **Superseded by:** —

## Context
Implements SRS §3 (roles) and §8/§10 (isolation); pairs with ADR-0013 RLS. An independent business
and a CA firm must both fit one model without a fork.

## Decision
1. **Unified tenancy:** an **Organization owns 1..N Companies**. Independent business = org with one
   company; CA firm = org with many client companies. One schema, no fork.
2. **Membership = (user × org × company? × role).** A user holds many memberships, so the same person
   is e.g. *Accountant* in Company A and *Auditor* in Company B. A membership with `company_id = NULL`
   is **org-scoped** (Org/CA-Firm Admin over all companies).
3. **Roles (SRS §3):** Platform Administrator (internal), Org Admin, CA/Tax Professional, Accountant,
   Business Owner, Finance Manager, Auditor, Data Entry Operator. Roles map to permission sets,
   evaluated **per company** (the mapping lives in code; a `roles` table is the referential catalogue).
4. **Visibility = company-scoped.** Granted a company ⇒ see all its data; admin sees the whole org.
   No per-record ownership visibility (books are shared within a company).
5. **Isolation (defence in depth):** app-layer role/permission checks per company **plus** Postgres
   RLS keyed on `org_id` + `company_id` (ADR-0013).
6. **Subscription forward-compat (hook only):** a plan attaches to the Organization and seat limits
   count memberships; the model leaves room for this with no rework.

## Reasons
- Mirrors the explainer's own example (CA firm over a client company).
- Per-company membership is the minimum that expresses "accountant here, auditor there" while keeping
  RLS simple (`company_id`).

## Alternatives considered
- Separate business-vs-firm account types — rejected: duplicated logic, harder RLS, painful upgrade.
- Per-record/assignment visibility — rejected now: unusual for shared company books; revisit if a DEO
  queue workflow needs it.

## Consequences
- Entities: `organizations`, `companies` (subsumes Phase-0 `clients`), `users` (global), `roles`,
  `memberships`. Implemented in plan 0002, phase B1.
