# ADR-0013: PostgreSQL as system-of-record — shared schema + RLS

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-24
- **Supersedes:** ADR-0007
- **Superseded by:** —

## Context
Phase-0 persisted only the client list in SQLite (ADR-0007). The SRS mandates a multi-tenant,
concurrent, double-entry platform: idempotent posting, period locks, row locking and exact decimals.
The migration trigger ADR-0007 named ("multi-writer concurrency or analytics") has fired.

## Decision
1. **PostgreSQL** is the single system-of-record, replacing SQLite, across dev/test/prod (via
   `DATABASE_URL`, 12-factor — P2). One engine everywhere.
2. **Tenant isolation = shared schema + Row-Level Security.** Every tenant-owned row carries
   `org_id` (and `company_id` where applicable); the application scopes every query and **Postgres
   RLS is the DB-layer backstop**. Hierarchy: Organization → Company → Financial Year.
3. **Access layer = SQLAlchemy 2.0 (typed) + Alembic**, behind the repository ports (P3). The domain
   stays ORM-free.
4. **Money/quantity** columns are `NUMERIC` mapped to Python `Decimal`, never float (scales settle in
   the engine design).

RLS session context (`app.current_org_id` / `app.current_company_id`) is set per request by the
session/repository layer, never by the domain.

## Reasons
- The engine invariants need ACID + row locking SQLite strains at under concurrent load.
- Shared-schema+RLS is the standard cost-effective multi-tenant model and gives defence-in-depth
  isolation at the DB layer.
- SQLAlchemy 2.0 + Alembic handle ~24 related entities and versioned migrations far more safely than
  hand-rolled SQL, while the ports keep the domain decoupled (P3).

## Alternatives considered
- **Keep SQLite for dev** — rejected: divergent RLS/decimal/locking semantics are too risky for an
  accounting engine.
- **Schema/DB-per-tenant** — rejected at this scale: provisioning + migration overhead outweighs the
  marginal isolation benefit over RLS. Revisit for an enterprise tenant demanding physical separation.
- **Raw SQL / SQLModel** — rejected: error-prone / less mature for complex queries + RLS wiring.

## Consequences
- Local dev needs Postgres (docker-compose) and Redis; the SQLite `ClientRepository` is retired
  (its single client ports into one organization + company on first run).
- Separate future ADRs own their own seams: Redis (cache), background processing, object storage.
- Implemented in the Auth + Onboarding build (`memory/plans/0002-auth-onboarding.md`, phases B0–B1).
