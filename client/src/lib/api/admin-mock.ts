/**
 * Dev-only in-memory mock of the plan 0023 admin API (AC3, AC5, AC8). The
 * demo user (`u_demo`) is the signed-in platform admin.
 */
import { GIB, MIB, MIN_LIMIT_BYTES, percentUsed } from "../storage";
import { ApiError } from "./errors";
import type {
  AdminJob,
  AdminJobs,
  AdminStorageCompany,
  AdminStorageOrg,
  JobState,
  StorageLimitPatch,
  StorageSettings,
  StorageSettingsPatch,
  AdminOrgDetail,
  AdminOrgRow,
  AdminPage,
  AdminUserDetail,
  AdminUserRow,
  AuditFilters,
  AuditItem,
  AuditTargetType,
  ListQuery,
} from "./admin";

const PAGE_SIZE = 50;
const ME = { id: "u_demo", email: "demo@ledgerline.app", name: "Demo Owner" };
const CREATED = "2026-10-01T09:00:00Z";

type User = Omit<AdminUserDetail, "org_count" | "memberships">;
type Org = Omit<AdminOrgDetail, "company_count" | "member_count" | "members">;
interface Link {
  org_id: string;
  user_id: string;
}

const user = (id: string, name: string, extra: Partial<User> = {}): User => ({
  id,
  name,
  email: `${name.split(" ")[0].toLowerCase()}@example.com`,
  status: "active",
  is_platform_admin: false,
  created_at: CREATED,
  suspended_at: null,
  suspended_by_email: null,
  suspension_reason: null,
  active_sessions: 1,
  ...extra,
});
const org = (id: string, name: string, company: string): Org => ({
  id,
  name,
  org_type: "business",
  status: "active",
  created_at: CREATED,
  suspended_at: null,
  suspended_by_email: null,
  suspension_reason: null,
  companies: [{ id: `c_${id}`, name: company, gstin: null, created_at: CREATED }],
});

interface StoredUsage {
  used: number;
  documents: number;
  mode: "default" | "custom" | "unlimited";
  bytes: number | null;
}

const job = (
  document_id: string,
  org_id: string,
  org_name: string,
  filename: string,
  status: AdminJob["status"],
  extraction_attempts: number,
  last_error_code: string | null
): Omit<AdminJob, "org_status"> => ({
  document_id,
  org_id,
  org_name,
  company_id: `c_${org_id}`,
  company_name: org_name,
  filename,
  status,
  extraction_attempts,
  updated_at: CREATED,
  idle_for_seconds: 5400,
  last_error_code,
});

/** AC8's resolver, for the mock only. */
function storageRow(companyId: string, name: string): AdminStorageCompany {
  const u = db.storage[companyId] ?? { used: 0, documents: 0, mode: "default", bytes: null };
  const fallback = db.settings.default_limit_bytes;
  const [limit, source] =
    u.mode === "unlimited"
      ? [null, "company_unlimited" as const]
      : u.mode === "custom"
        ? [u.bytes, "company_custom" as const]
        : [fallback, fallback === null ? ("none" as const) : ("platform_default" as const)];
  return {
    company_id: companyId,
    name,
    retention_years: 8,
    used_bytes: u.used,
    documents_stored: u.documents,
    limit_mode: u.mode,
    limit_bytes: u.bytes,
    effective_limit_bytes: limit,
    limit_source: source,
    percent: percentUsed(u.used, limit),
  };
}

function checkLimit(bytes: number) {
  if (!(bytes >= MIN_LIMIT_BYTES)) fail(422, "invalid_limit");
}

function seed() {
  return {
    users: [
      user("u_demo", "Demo Owner", { email: ME.email, is_platform_admin: true }),
      user("u_asha", "Asha Rao"),
      user("u_vik", "Vikram Shah", { active_sessions: 2 }),
    ],
    orgs: [
      org("o_sun", "Sunrise Electronics", "Sunrise Electronics Pvt Ltd"),
      org("o_ca", "Mehta & Co", "Mehta Traders"),
    ],
    links: [
      { org_id: "o_sun", user_id: "u_asha" },
      { org_id: "o_sun", user_id: "u_vik" },
      { org_id: "o_ca", user_id: "u_vik" },
    ] as Link[],
    audit: [] as AuditItem[],
    jobs: [
      job("d_1", "o_sun", "Sunrise Electronics", "march-bill.pdf", "failed", 5, "ocr_failed"),
      job("d_2", "o_ca", "Mehta & Co", "scan-014.jpg", "queued", 0, null),
    ],
    settings: {
      default_limit_bytes: null,
      warn_percent: 80,
      updated_at: null,
      updated_by_email: null,
    } as StorageSettings,
    /** per company: usage and the override */
    storage: {
      c_o_sun: { used: 4.5 * GIB, documents: 1200, mode: "default", bytes: null },
      c_o_ca: { used: 200 * MIB, documents: 60, mode: "default", bytes: null },
    } as Record<string, StoredUsage>,
  };
}
let db = seed();

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
function fail(status: number, code: string): never {
  throw new ApiError(code, status, { code });
}
const findOrg = (id: string) => db.orgs.find((o) => o.id === id) ?? fail(404, "not_found");
const findUser = (id: string) => db.users.find((u) => u.id === id) ?? fail(404, "not_found");

function paged<T>(items: T[], page = 1): AdminPage<T> {
  return {
    items: items.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
    total: items.length,
    page,
    page_size: PAGE_SIZE,
  };
}

function orgDetail(o: Org): AdminOrgDetail {
  const members = db.links
    .filter((l) => l.org_id === o.id)
    .map((l) => {
      const u = findUser(l.user_id);
      return {
        user_id: u.id,
        email: u.email,
        name: u.name,
        user_status: u.status,
        role: "accountant" as const,
        company_id: o.companies[0]?.id ?? null,
        membership_status: "active" as const,
      };
    });
  return clone({
    ...o,
    members,
    member_count: members.length,
    company_count: o.companies.length,
  });
}

function userDetail(u: User): AdminUserDetail {
  const memberships = db.links
    .filter((l) => l.user_id === u.id)
    .map((l) => {
      const o = findOrg(l.org_id);
      return {
        org_id: o.id,
        org_name: o.name,
        org_status: o.status,
        role: "accountant" as const,
        company_id: o.companies[0]?.id ?? null,
        company_name: o.companies[0]?.name ?? null,
        status: "active" as const,
      };
    });
  return clone({ ...u, memberships, org_count: memberships.length });
}

function record(
  action: string,
  target_type: AuditTargetType,
  target_id: string,
  reason: string | null = null
) {
  db.audit.unshift({
    id: `a_${db.audit.length + 1}`,
    created_at: new Date().toISOString(),
    actor_user_id: ME.id,
    actor_label: ME.email,
    action,
    target_type,
    target_id,
    reason,
    before_json: null,
    after_json: null,
  });
}

function checkReason(reason: string): string {
  const r = reason.trim();
  if (r.length < 5 || r.length > 500) fail(422, "invalid_reason");
  return r;
}
function suspendFields(reason: string) {
  return {
    status: "suspended" as const,
    suspended_at: new Date().toISOString(),
    suspended_by_email: ME.email,
    suspension_reason: reason,
  };
}
const CLEARED = {
  status: "active" as const,
  suspended_at: null,
  suspended_by_email: null,
  suspension_reason: null,
};

const matches = (q: string | undefined, ...values: string[]) =>
  !q || values.some((v) => v.toLowerCase().includes(q.toLowerCase()));

export const adminMock = {
  reset() {
    db = seed();
  },
  async overview() {
    return {
      orgs: { total: db.orgs.length, suspended: db.orgs.filter((o) => o.status === "suspended").length },
      companies: { total: db.orgs.reduce((n, o) => n + o.companies.length, 0) },
      users: {
        total: db.users.length,
        suspended: db.users.filter((u) => u.status === "suspended").length,
        platform_admins: db.users.filter((u) => u.is_platform_admin).length,
      },
    };
  },
  async listOrgs({ q, status, page }: ListQuery): Promise<AdminPage<AdminOrgRow>> {
    return paged(
      db.orgs
        .filter((o) => matches(q, o.name) && (!status || o.status === status))
        .map(orgDetail),
      page
    );
  },
  async getOrg(id: string) {
    return orgDetail(findOrg(id));
  },
  async suspendOrg(id: string, reason: string) {
    const o = findOrg(id);
    if (o.status === "suspended") fail(409, "already_suspended");
    const r = checkReason(reason);
    Object.assign(o, suspendFields(r));
    for (const l of db.links) if (l.org_id === id) findUser(l.user_id).active_sessions = 0;
    record("org.suspend", "org", id, r);
    return orgDetail(o);
  },
  async reactivateOrg(id: string, reason?: string) {
    const o = findOrg(id);
    if (o.status !== "suspended") fail(409, "not_suspended");
    Object.assign(o, CLEARED);
    record("org.reactivate", "org", id, reason ?? null);
    return orgDetail(o);
  },
  async listUsers({ q, status, page }: ListQuery): Promise<AdminPage<AdminUserRow>> {
    return paged(
      db.users
        .filter((u) => matches(q, u.name, u.email) && (!status || u.status === status))
        .map(userDetail),
      page
    );
  },
  async getUser(id: string) {
    return userDetail(findUser(id));
  },
  async suspendUser(id: string, reason: string) {
    const u = findUser(id);
    if (id === ME.id) fail(409, "cannot_suspend_self");
    if (u.is_platform_admin) fail(409, "target_is_platform_admin");
    if (u.status === "suspended") fail(409, "already_suspended");
    const r = checkReason(reason);
    Object.assign(u, suspendFields(r), { active_sessions: 0 });
    record("user.suspend", "user", id, r);
    return userDetail(u);
  },
  async reactivateUser(id: string, reason?: string) {
    const u = findUser(id);
    if (u.status !== "suspended" && u.status !== "disabled") fail(409, "not_suspended");
    Object.assign(u, CLEARED);
    record("user.reactivate", "user", id, reason ?? null);
    return userDetail(u);
  },
  async endSessions(id: string) {
    const u = findUser(id);
    u.active_sessions = 0;
    record("user.end_sessions", "user", id);
    return userDetail(u);
  },
  async listAudit(f: AuditFilters) {
    return paged(
      db.audit.filter(
        (a) =>
          (!f.target_type || a.target_type === f.target_type) &&
          (!f.target_id || a.target_id === f.target_id) &&
          (!f.actor_user_id || a.actor_user_id === f.actor_user_id) &&
          (!f.action || a.action === f.action) &&
          (!f.from || a.created_at >= f.from) &&
          (!f.to || a.created_at <= f.to)
      ),
      f.page
    );
  },
  async listAdmins() {
    return db.users
      .filter((u) => u.is_platform_admin)
      .map(({ id, email, name }) => ({ id, email, name }));
  },
  async listJobs({ state, org_id }: { state: JobState; org_id?: string }): Promise<AdminJobs> {
    const items = db.jobs
      .filter(
        (j) =>
          (!org_id || j.org_id === org_id) &&
          (state === "all_open" || (state === "failed") === (j.status === "failed"))
      )
      .map((j) => ({ ...j, org_status: findOrg(j.org_id).status }));
    return clone({ items, capped: false });
  },
  async requeue(documentId: string) {
    const j = db.jobs.find((x) => x.document_id === documentId) ?? fail(404, "not_found");
    if (findOrg(j.org_id).status === "suspended") fail(409, "org_suspended");
    // queued again and no longer idle, so it leaves the list
    db.jobs = db.jobs.filter((x) => x !== j);
    record("document.requeue", "document", documentId);
    return {};
  },
  async listStorage(page: number): Promise<AdminPage<AdminStorageOrg>> {
    return paged(
      db.orgs.map((o) => {
        const companies = o.companies.map((c) => storageRow(c.id, c.name));
        return {
          org_id: o.id,
          name: o.name,
          used_bytes: companies.reduce((n, c) => n + c.used_bytes, 0),
          documents_stored: companies.reduce((n, c) => n + c.documents_stored, 0),
          companies,
        };
      }),
      page
    );
  },
  async getStorageSettings() {
    return clone(db.settings);
  },
  async updateStorageSettings({ reason, ...changes }: StorageSettingsPatch) {
    checkReason(reason);
    if (typeof changes.default_limit_bytes === "number") checkLimit(changes.default_limit_bytes);
    const w = changes.warn_percent;
    if (w !== undefined && !(w >= 50 && w <= 99)) fail(422, "invalid_warn_percent");
    Object.assign(db.settings, changes, {
      updated_at: new Date().toISOString(),
      updated_by_email: ME.email,
    });
    record("platform.setting", "platform", "00000000-0000-0000-0000-000000000000", reason);
    return clone(db.settings);
  },
  async setStorageLimit(companyId: string, { mode, limit_bytes, reason }: StorageLimitPatch) {
    checkReason(reason);
    const company =
      db.orgs.flatMap((o) => o.companies).find((c) => c.id === companyId) ?? fail(404, "not_found");
    if ((mode === "custom") !== (limit_bytes !== undefined)) fail(422, "invalid_limit");
    if (limit_bytes !== undefined) checkLimit(limit_bytes);
    db.storage[companyId] ??= { used: 0, documents: 0, mode: "default", bytes: null };
    Object.assign(db.storage[companyId], { mode, bytes: limit_bytes ?? null });
    record("company.storage_limit", "company", companyId, reason);
    const row = storageRow(companyId, company.name);
    const limit = row.effective_limit_bytes;
    return { ...row, over_limit: limit !== null && row.used_bytes > limit };
  },
  /** GET /company/storage, for the demo session's company. */
  async companyStorage() {
    const row = storageRow("c_o_sun", "");
    return {
      used_bytes: row.used_bytes,
      limit_bytes: row.effective_limit_bytes,
      percent: row.percent,
      warn_percent: db.settings.warn_percent,
    };
  },
};
