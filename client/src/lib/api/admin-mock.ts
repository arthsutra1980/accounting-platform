/**
 * Dev-only in-memory mock of the plan 0023 admin API (AC3, AC5 Phase A). The
 * demo user (`u_demo`) is the signed-in platform admin.
 */
import { ApiError } from "./errors";
import type {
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
};
