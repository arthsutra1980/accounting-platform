/**
 * Plan 0023 AC5 Phase A — the platform admin API (`/api/v1/admin/*`). Every
 * route is guarded on the server; in dev the in-memory mock answers.
 */
import { authMockEnabled } from "./auth";
import { adminMock } from "./admin-mock";
import type { MembershipStatus, OrgType, Role, UserStatus } from "./auth-types";
import { apiFetch, apiPost } from "./client";
import { ApiError } from "./errors";

export type OrgStatus = "active" | "suspended";

export interface AdminPage<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
export const ADMIN_PAGE_SIZE = 50;

export interface AdminOverview {
  orgs: { total: number; suspended: number };
  companies: { total: number };
  users: { total: number; suspended: number; platform_admins: number };
}

export interface AdminOrgRow {
  id: string;
  name: string;
  org_type: OrgType;
  status: OrgStatus;
  created_at: string;
  company_count: number;
  member_count: number;
  suspended_at: string | null;
}
export interface AdminOrgMember {
  user_id: string;
  email: string;
  name: string;
  user_status: UserStatus;
  role: Role | null;
  company_id: string | null;
  membership_status: MembershipStatus;
}
export interface AdminOrgDetail extends AdminOrgRow {
  suspension_reason: string | null;
  suspended_by_email: string | null;
  companies: { id: string; name: string; gstin: string | null; created_at: string }[];
  members: AdminOrgMember[];
}

export interface AdminUserRow {
  id: string;
  email: string;
  name: string;
  status: UserStatus;
  is_platform_admin: boolean;
  created_at: string;
  org_count: number;
}
export interface AdminUserMembership {
  org_id: string;
  org_name: string;
  org_status: OrgStatus;
  role: Role | null;
  company_id: string | null;
  company_name: string | null;
  status: MembershipStatus;
}
export interface AdminUserDetail extends AdminUserRow {
  suspended_at: string | null;
  suspended_by_email?: string | null;
  suspension_reason: string | null;
  memberships: AdminUserMembership[];
  active_sessions: number;
}

export type AuditTargetType = "user" | "org" | "company" | "document" | "platform";
export const AUDIT_ACTIONS = [
  "user.suspend",
  "user.reactivate",
  "user.end_sessions",
  "org.suspend",
  "org.reactivate",
  "admin.grant",
  "admin.revoke",
  "document.requeue",
  "company.storage_limit",
  "platform.setting",
] as const;
export interface AuditItem {
  id: string;
  created_at: string;
  actor_user_id: string | null;
  actor_label: string;
  action: string;
  target_type: AuditTargetType;
  target_id: string;
  reason: string | null;
  before_json: Record<string, unknown> | null;
  after_json: Record<string, unknown> | null;
}
export interface AuditFilters {
  target_type?: string;
  target_id?: string;
  actor_user_id?: string;
  action?: string;
  /** ISO-8601 instants */
  from?: string;
  to?: string;
  page?: number;
}

export interface PlatformAdmin {
  id: string;
  email: string;
  name: string;
}

export interface ListQuery {
  q?: string;
  status?: string;
  page?: number;
}

const BASE = "/api/v1/admin";
const id_ = encodeURIComponent;

function query(params: object): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params))
    if (v !== undefined && v !== "") p.set(k, String(v));
  p.set("page_size", String(ADMIN_PAGE_SIZE));
  return `?${p}`;
}

/** AC3 guard codes and validation, in words. */
const REFUSALS: Record<string, string> = {
  cannot_suspend_self: "You can't suspend your own account.",
  target_is_platform_admin:
    "This person is a platform admin. Revoke admin access from the server first.",
  already_suspended: "Already suspended. Reload to see the current state.",
  not_suspended: "Not suspended. Reload to see the current state.",
};
export function adminErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const code = (err.detail as { code?: string } | undefined)?.code;
    return (code && REFUSALS[code]) || err.message;
  }
  return "Something went wrong. Please try again.";
}

/** 409 guards and 422 are shown in the dialog. */
const act = <T>(path: string, body: unknown) => apiPost<T>(path, body, [409, 422]);
const reasonBody = (reason?: string) => (reason ? { reason } : {});

export function getOverview(): Promise<AdminOverview> {
  if (authMockEnabled()) return adminMock.overview();
  return apiFetch(`${BASE}/overview`);
}

export function listOrgs(q: ListQuery = {}): Promise<AdminPage<AdminOrgRow>> {
  if (authMockEnabled()) return adminMock.listOrgs(q);
  return apiFetch(`${BASE}/orgs${query(q)}`);
}
export function getOrg(id: string): Promise<AdminOrgDetail> {
  if (authMockEnabled()) return adminMock.getOrg(id);
  return apiFetch(`${BASE}/orgs/${id_(id)}`);
}
export function suspendOrg(id: string, reason: string): Promise<AdminOrgDetail> {
  if (authMockEnabled()) return adminMock.suspendOrg(id, reason);
  return act(`${BASE}/orgs/${id_(id)}/suspend`, { reason });
}
export function reactivateOrg(id: string, reason?: string): Promise<AdminOrgDetail> {
  if (authMockEnabled()) return adminMock.reactivateOrg(id, reason);
  return act(`${BASE}/orgs/${id_(id)}/reactivate`, reasonBody(reason));
}

export function listUsers(q: ListQuery = {}): Promise<AdminPage<AdminUserRow>> {
  if (authMockEnabled()) return adminMock.listUsers(q);
  return apiFetch(`${BASE}/users${query(q)}`);
}
export function getUser(id: string): Promise<AdminUserDetail> {
  if (authMockEnabled()) return adminMock.getUser(id);
  return apiFetch(`${BASE}/users/${id_(id)}`);
}
export function suspendUser(id: string, reason: string): Promise<AdminUserDetail> {
  if (authMockEnabled()) return adminMock.suspendUser(id, reason);
  return act(`${BASE}/users/${id_(id)}/suspend`, { reason });
}
export function reactivateUser(id: string, reason?: string): Promise<AdminUserDetail> {
  if (authMockEnabled()) return adminMock.reactivateUser(id, reason);
  return act(`${BASE}/users/${id_(id)}/reactivate`, reasonBody(reason));
}
export function endUserSessions(id: string): Promise<AdminUserDetail> {
  if (authMockEnabled()) return adminMock.endSessions(id);
  return act(`${BASE}/users/${id_(id)}/end-sessions`, {});
}

export function listAudit(f: AuditFilters = {}): Promise<AdminPage<AuditItem>> {
  if (authMockEnabled()) return adminMock.listAudit(f);
  return apiFetch(`${BASE}/audit${query(f)}`);
}
export function listAdmins(): Promise<PlatformAdmin[]> {
  if (authMockEnabled()) return adminMock.listAdmins();
  return apiFetch(`${BASE}/admins`);
}
