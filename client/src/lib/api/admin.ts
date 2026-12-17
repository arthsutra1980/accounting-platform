/**
 * Plan 0023 AC5 — the platform admin API (`/api/v1/admin/*`). Every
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
  org_suspended: "This organization is suspended. Reactivate it first.",
  not_requeueable: "This document can't be re-queued any more. Reload to see its state.",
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

// ——— Phase B: jobs and storage ——————————————————————————————————————

export type JobState = "stuck" | "failed" | "all_open";

export interface AdminJob {
  document_id: string;
  org_id: string;
  org_name: string;
  org_status: OrgStatus;
  company_id: string;
  company_name: string;
  filename: string;
  status: "queued" | "processing" | "failed";
  extraction_attempts: number;
  updated_at: string;
  idle_for_seconds: number;
  last_error_code: string | null;
}
export interface AdminJobs {
  items: AdminJob[];
  /** true when the server stopped at 500 rows */
  capped: boolean;
}

export type LimitMode = "default" | "custom" | "unlimited";
export type LimitSource =
  | "company_unlimited"
  | "company_custom"
  | "platform_default"
  | "none";

export interface AdminStorageCompany {
  company_id: string;
  name: string;
  retention_years: number;
  used_bytes: number;
  documents_stored: number;
  limit_mode: LimitMode;
  /** set only for a custom limit */
  limit_bytes: number | null;
  /** null when unlimited */
  effective_limit_bytes: number | null;
  limit_source: LimitSource;
  percent: number | null;
  over_limit?: boolean;
}
export interface AdminStorageOrg {
  org_id: string;
  name: string;
  used_bytes: number;
  documents_stored: number;
  companies: AdminStorageCompany[];
}

export interface StorageSettings {
  /** null: no default limit */
  default_limit_bytes: number | null;
  warn_percent: number;
  updated_at: string | null;
  updated_by_email: string | null;
}
export interface StorageSettingsPatch {
  default_limit_bytes?: number | null;
  warn_percent?: number;
  reason: string;
}
export interface StorageLimitPatch {
  mode: LimitMode;
  /** only with mode "custom" */
  limit_bytes?: number;
  reason: string;
}

const patch = <T>(path: string, body: unknown) =>
  apiFetch<T>(
    path,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    [409, 422]
  );

export function listJobs(f: { state: JobState; org_id?: string }): Promise<AdminJobs> {
  if (authMockEnabled()) return adminMock.listJobs(f);
  const p = new URLSearchParams({ state: f.state });
  if (f.org_id) p.set("org_id", f.org_id);
  return apiFetch(`${BASE}/jobs?${p}`);
}
export function requeueDocument(job: {
  document_id: string;
  org_id: string;
  company_id: string;
}): Promise<unknown> {
  if (authMockEnabled()) return adminMock.requeue(job.document_id);
  return act(`${BASE}/documents/${id_(job.document_id)}/requeue`, {
    org_id: job.org_id,
    company_id: job.company_id,
  });
}

/** Every org (up to the server's page maximum), for a filter's options. */
export async function listOrgOptions(): Promise<{ id: string; name: string }[]> {
  const page = authMockEnabled()
    ? await adminMock.listOrgs({})
    : await apiFetch<AdminPage<AdminOrgRow>>(`${BASE}/orgs?page_size=200`);
  return page.items.map(({ id, name }) => ({ id, name }));
}

export async function listStorage(page = 1): Promise<AdminPage<AdminStorageOrg>> {
  if (authMockEnabled()) return adminMock.listStorage(page);
  const res = await apiFetch<AdminPage<AdminStorageOrg> | AdminStorageOrg[]>(
    `${BASE}/storage${query({ page })}`
  );
  return Array.isArray(res)
    ? { items: res, total: res.length, page: 1, page_size: Math.max(1, res.length) }
    : res;
}
export function getStorageSettings(): Promise<StorageSettings> {
  if (authMockEnabled()) return adminMock.getStorageSettings();
  return apiFetch(`${BASE}/settings/storage`);
}
export function updateStorageSettings(body: StorageSettingsPatch): Promise<StorageSettings> {
  if (authMockEnabled()) return adminMock.updateStorageSettings(body);
  return patch(`${BASE}/settings/storage`, body);
}
export function setStorageLimit(
  companyId: string,
  body: StorageLimitPatch
): Promise<AdminStorageCompany> {
  if (authMockEnabled()) return adminMock.setStorageLimit(companyId, body);
  return patch(`${BASE}/companies/${id_(companyId)}/storage-limit`, body);
}
