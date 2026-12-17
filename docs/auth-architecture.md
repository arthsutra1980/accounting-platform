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

- **Identity plane** — `users`, `organizations`, `companies`, `memberships`, `user_invitations`,
  `platform_audit_logs`.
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
   revoke) is simply absent in Redis, so revoke takes effect on the very next request. The same
   dependency is the **access gate** (below).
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

### Access gate (suspension)

Every route that uses a session goes through `get_current_session`, which also loads the user and
the active org (identity plane, by primary key):

| Condition | Result |
|---|---|
| user missing, `suspended` or `disabled` | session destroyed, **401** `{code: "account_suspended", message, reason, notice}` |
| active org `suspended` | session destroyed, **401** `{code: "org_suspended", message, reason, notice}` |

`POST /auth/logout` does not use the gate and keeps working. The OAuth callback refuses the same
people before creating a session and redirects to `/login?error=suspended|org_suspended&notice=…`;
memberships in suspended orgs are skipped when picking the active context, `/auth/me` leaves those
orgs out, and switching into one is **403** `org_suspended`. Signing in never changes a `suspended`
or `disabled` status.

The gate only looks at the *active* org, so every route that names an org in its path
(`/orgs/{org_id}/…`) also refuses a suspended one with **403** `{code: "org_suspended", message}`
(`assert_org_permission` / `assert_org_not_suspended`). Admin routes are exempt. A platform admin
whose orgs are all suspended (or who has none) is not refused at login: they get a session with no
active org and are redirected to `/admin`.

The suspended person sees the reason, but it never travels in a URL: `notice` is an opaque
15-minute token (the signed-link signer with its own derived key), and
`GET /auth/suspension-notice?token=…` reads the reason live.

While an org is suspended its queued documents are not read (no attempt is counted) and the stale
re-queue sweep skips it; after reactivation the next sweep picks them up. Suspension deletes
nothing, and retention keeps running.

### Platform admin

Platform admins (the LedgerFlow team) are `users.is_platform_admin`, granted and revoked **only by
CLI** (`python -m app.admin_cli`, see the repository README). This is unrelated to the older org
role `platform_admin`, which invitations and reassignment no longer accept (existing memberships
keep working). Every `/api/v1/admin/*` route depends on `require_platform_admin`, which reads the
flag from the DB on each request (**403** `not_platform_admin`), so a revoke needs no re-login.
Admin responses are `Cache-Control: no-store`. Admin reads are identity plane, except the OCR jobs
and storage routes, which visit documents one company at a time under that company's RLS context. No RLS bypass
exists. Each action writes one row to the append-only `platform_audit_logs` (identity plane,
because `audit_logs` is company-scoped), in the same transaction as the change; sessions are
destroyed after it commits.

### Storage limits

A company's usage is the bytes of the originals it still keeps. No cap is written in code or config:
the platform default (seeded **no limit**) and warning % live in `platform_settings`, each company is
`default | custom | unlimited`, and `services/storage_quota.effective_limit` alone turns these into a
limit (subscription plans and add-ons plug in there). `POST /api/v1/extract` refuses a whole batch
that would pass it with **409** `storage_limit_reached`, before anything is stored; nothing else is
blocked.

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
| `GET /api/v1/auth/me` | session | user (with `is_platform_admin`) + memberships + orgs + active context |
| `GET /api/v1/auth/suspension-notice` | notice token | why the holder is suspended, read live; 404 `notice_not_found` |
| `GET /api/v1/admin/overview` · `admins` · `audit` | platform admin | counts · admin list · platform audit log ([snapshot](api/openapi-admin.json)) |
| `GET /api/v1/admin/orgs` · `orgs/{id}` · `users` · `users/{id}` | platform admin | cross-org lists (`page`, `page_size` ≤ 200) and detail |
| `POST /api/v1/admin/orgs/{id}/suspend` · `reactivate` | platform admin | `{reason}` (required to suspend, 5–500 chars) |
| `POST /api/v1/admin/users/{id}/suspend` · `reactivate` · `end-sessions` | platform admin | same; 409 `cannot_suspend_self` · `target_is_platform_admin` · `already_suspended` · `not_suspended` |
| `GET /api/v1/admin/jobs` | platform admin | stuck / failed OCR documents across tenants (`state`, `org_id`), longest idle first, at most 500 (`capped`) |
| `POST /api/v1/admin/documents/{id}/requeue` | platform admin | `{org_id, company_id}`; attempts reset to 0; 409 `org_suspended` · `not_requeueable` |
| `GET /api/v1/admin/settings/storage` · `PATCH` | platform admin | `{default_limit_bytes, warn_percent}` (`null` = no limit; ≥ 100 MiB, warn 50–99, `reason` required) |
| `GET /api/v1/admin/storage` | platform admin | per org (paged) and company: usage, limit mode, effective limit and its source |
| `PATCH /api/v1/admin/companies/{id}/storage-limit` | platform admin | `{mode: default\|custom\|unlimited, limit_bytes?, reason}`; `over_limit` in the answer |
| `GET /api/v1/company/storage` | `documents:read` | `{used_bytes, limit_bytes, percent, warn_percent}` for the active company |
| `POST /api/v1/orgs` | user | create org (+ creator org-admin) |
| `POST /api/v1/orgs/{id}/companies` | `org:manage` | create company |
| `POST/GET /api/v1/orgs/{id}/invitations` · `.../{id}/resend` | `users:manage` | invite + resend |
| `POST /api/v1/invitations/accept` | user | accept by token |
| `GET/PATCH /api/v1/orgs/{id}/users` | `users:manage` | list / reassign / revoke |
| `POST /api/v1/session/active-org` · `active-company` | session | switch active context |
| `POST /api/v1/extract` | `documents:write` | tenant-scoped; content-checked upload; persists `documents` + originals |
| `PUT /api/v1/documents/{id}/extraction` | `documents:write` | RLS-scoped; saves the reviewed reading |
| `GET /api/v1/documents` · `/api/v1/documents/{id}` | `documents:read` | RLS-scoped history |
| `POST /api/v1/export/*` · `/api/v1/recompute` | `documents:*` | scoped to active company |
