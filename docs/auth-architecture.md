# Auth & Multi-Tenancy Architecture

How sign-in, tenancy and isolation work in the LedgerFlow server. Decisions:
[ADR-0013](decisions/0013-postgres-system-of-record.md) (Postgres + RLS),
[ADR-0015](decisions/0015-auth-identity.md) (OAuth + Redis sessions),
[ADR-0016](decisions/0016-tenancy-rbac.md) (tenancy + RBAC),
[ADR-0017](decisions/0017-user-onboarding.md) (onboarding),
[ADR-0018](decisions/0018-auth-integration.md) (integration). Diagrams:
[diagrams/auth-flow.md](diagrams/auth-flow.md).

---

## 1. Two data planes

The design splits data by how isolation is enforced — this resolves the RLS bootstrap problem (you
cannot tenant-RLS the tables that *define* tenancy):

- **Identity plane** — `users`, `organizations`, `companies`, `memberships`, `user_invitations`.
  Enforced by **application logic**: a user sees the orgs/companies they hold memberships in.
  Onboarding writes here via a privileged service path, outside tenant RLS.
- **Tenant-data plane** — business data (today `documents`; later vouchers/ledgers/…). Every row
  carries `org_id` + `company_id`; enforced by **Postgres Row-Level Security** scoped to the
  session's active org + company. Tables `ENABLE` **and** `FORCE` RLS, so even the table owner (the
  role the app connects as) is subject to the policy.

**Convention for every future tenant-data table:** carry `org_id` + `company_id`, `ENABLE`+`FORCE`
RLS, and add one `FOR ALL` policy using the two GUCs with a matching `WITH CHECK`.

---

## 2. Identity & tenancy model

- **Global users.** One `users` row per person, keyed by Google `sub` + verified email. A person may
  hold memberships across many organizations.
- **Organization owns 1..N Companies.** Independent business = 1 company; CA firm = N.
- **Membership = (user × org × company? × role).** `company_id = NULL` ⇒ an org-scoped role (Org
  Admin over all companies); a set `company_id` ⇒ a per-company role. Status: `invited` → `active`
  → `revoked`.
- **Roles** (SRS §3) map to permission **sets** in code (`app.services.authz`); the `roles` table is
  the referential catalogue. Permissions are evaluated **per active company**.
- **Session** carries `user_id`, `active_org_id`, `active_company_id` — both switchable
  (org-switcher + company-switcher). RLS context derives from the active org + company.

---

## 3. Request pipeline

```
cookie → Redis session → tenant-context (RLS GUCs on the txn) → authz (perm per active company) → handler
```

1. **Session** (`get_current_session`) — the signed cookie carries an opaque Redis session id;
   resolving it gives the user + active context, or **401**. A destroyed session (logout / admin
   revoke) is simply absent in Redis, so revoke takes effect on the very next request.
2. **Tenant context** (`tenant_context`) — sets `app.current_org_id` / `app.current_company_id` on
   the request's single DB transaction via `set_config(..., true)` (transaction-local), so every
   tenant-data query is RLS-scoped. Identity-plane routes skip this.
3. **Authorization** (`require_permission` / `assert_org_permission`) — loads the caller's
   memberships in the active (or path) org, maps roles → permissions for the active company, and
   enforces one permission (403 otherwise).
4. **Handler** — tenant-data queries are already filtered; the invoice path additionally runs under
   `use_company(active_company)` so classify/exporters post into the active company's books.

The DB session (`get_db`) opens one transaction per request; it is the unit the RLS GUCs are set
within and it commits/rolls back at the end — a pooled connection never leaks one request's tenant
scope into the next.

---

## 4. Ports & adapters (all at real seams, P3)

| Port | Adapter(s) | Purpose |
|---|---|---|
| `IdentityProvider` | `GoogleOAuthProvider` | Google OAuth 2.0 (Auth Code + PKCE), returns a verified identity |
| `SessionStore` | `RedisSessionStore` | server-side sessions; `destroy_all_for_user` = instant revoke |
| `UserRepo`/`OrgRepo`/`CompanyRepo`/`MembershipRepo`/`InvitationRepo`/`DocumentRepo` | SQLAlchemy | identity + document persistence (ORM-free ports) |
| `EmailSender` | `LogEmailSender` (dev) / `ResendEmailSender` (prod) | invite email; env-selected `EMAIL_PROVIDER` |

The composition root (`app/deps.py`) wires adapters by env (P1/P2). The domain stays ORM-free.

---

## 5. Onboarding flows

- **Self-serve org:** Google sign-in with no matching invite → create Organization → create first
  Company (minimal identity: name, GSTIN→state, PAN, FY start) → creator becomes org admin.
- **Worker invite:** admin creates by email + role/company grants → `user_invitations` row +
  `invited` memberships → tokenised link (token **hashed at rest**, ~7-day expiry) via `EmailSender`.
  Sign-in with the matching verified email activates the memberships (auto on login, or via the
  explicit accept endpoint). Edge cases: mismatch / expired / used / revoked / duplicate.
- **Revoke:** soft-deactivate the membership + `destroy_all_for_user` → access lost next request;
  authored records retained.

---

## 6. Endpoint surface

| Method & path | Auth | Notes |
|---|---|---|
| `GET /api/v1/auth/login` | — | redirect to Google; signed state/PKCE cookie |
| `GET /api/v1/auth/callback` | — | exchange → upsert user → accept invites → session + cookie |
| `POST /api/v1/auth/logout` | session | destroy session + clear cookie |
| `GET /api/v1/auth/me` | session | user + memberships + orgs + active context |
| `POST /api/v1/orgs` | user | create org (+ creator org-admin) |
| `POST /api/v1/orgs/{id}/companies` | `org:manage` | create company |
| `POST/GET /api/v1/orgs/{id}/invitations` · `.../{id}/resend` | `users:manage` | invite + resend |
| `POST /api/v1/invitations/accept` | user | accept by token |
| `GET/PATCH /api/v1/orgs/{id}/users` | `users:manage` | list / reassign / revoke |
| `POST /api/v1/session/active-org` · `active-company` | session | switch active context |
| `POST /api/v1/extract` · `/api/v1/import/gstr2a` | `documents:write` | tenant-scoped; content-checked upload; persists `documents` + originals |
| `PUT /api/v1/documents/{id}/extraction` | `documents:write` | RLS-scoped; saves the reviewed reading |
| `GET /api/v1/documents` · `/api/v1/documents/{id}` | `documents:read` | RLS-scoped history |
| `POST /api/v1/export/*` · `/api/v1/recompute` | `documents:*` | scoped to active company |
