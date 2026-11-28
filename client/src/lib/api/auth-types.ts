/**
 * Identity / tenancy contract (ADR-0015/0016/0017/0018).
 * Mirrors the backend auth surface documented in memory/design.md
 * ("Auth integration architecture"). Kept in sync by hand for now.
 *
 * Full contract (incl. the dev mock) is recorded in the shared session notes:
 * side-session-notes/.../frontend-auth-contract.md
 */

/** The 8 SRS roles, slugged. `null` membership role = plain member. */
export type Role =
  | "platform_admin"
  | "org_admin"
  | "ca_professional"
  | "accountant"
  | "business_owner"
  | "finance_manager"
  | "auditor"
  | "data_entry_operator";

export type OrgType = "business" | "ca_firm";

export type UserStatus = "active" | "invited" | "revoked";

export interface SessionUser {
  id: string;
  email: string;
  name: string;
  status: UserStatus;
}

export interface CompanyRef {
  id: string;
  name: string;
  gstin?: string;
  state_code?: string;
  /** caller's role in this company (admins see an effective role) */
  role: Role | null;
}

export interface OrgRef {
  id: string;
  name: string;
  /** caller's org-scoped role, or null if only company-scoped */
  role: Role | null;
  companies: CompanyRef[];
}

export interface ActiveContext {
  org_id: string | null;
  company_id: string | null;
}

/** GET /auth/me (and the body returned by org/company switch). */
export interface AuthMe {
  user: SessionUser;
  active: ActiveContext;
  orgs: OrgRef[];
}

// ——— onboarding + user management ————————————————————————————————————

export interface CreateOrgResult {
  org: { id: string; name: string };
  active: ActiveContext;
}

export interface CreateCompanyInput {
  name: string;
  gstin: string;
  pan: string;
  fy_start: string; // ISO date, e.g. "2026-04-01"
}

export interface Member {
  membership_id: string;
  user: { id: string; email: string; name: string };
  company_id: string | null;
  company_name: string | null;
  role: Role;
  status: UserStatus;
}

export interface Invitation {
  id: string;
  email: string;
  status: "pending" | "accepted" | "revoked" | "expired";
  expires_at: string;
}

export interface InviteGrant {
  company_id: string;
  role: Role;
}

export interface InviteInput {
  email: string;
  roles: InviteGrant[];
}

export type AcceptReason =
  | "invalid"
  | "expired"
  | "used"
  | "revoked"
  | "mismatch";

export interface AcceptResult {
  activated: boolean;
  active?: ActiveContext;
  reason?: AcceptReason;
}

/**
 * A persisted, company-scoped document row (GET /api/v1/documents).
 * The list endpoint is lean; party/invoice/total come from the full row
 * (GET /api/v1/documents/{id}) so they're optional here.
 */
export interface DocumentRow {
  id: string;
  filename: string;
  kind: string;
  status: string;
  created_at: string;
  party_name?: string;
  invoice_number?: string;
  total?: number;
}

/** Human labels for roles (UI). */
export const ROLE_LABELS: Record<Role, string> = {
  platform_admin: "Platform Admin",
  org_admin: "Org Admin",
  ca_professional: "CA / Tax Professional",
  accountant: "Accountant",
  business_owner: "Business Owner",
  finance_manager: "Finance Manager",
  auditor: "Auditor",
  data_entry_operator: "Data Entry Operator",
};

/** Roles an admin can assign when inviting workers. */
export const ASSIGNABLE_ROLES: Role[] = [
  "ca_professional",
  "accountant",
  "business_owner",
  "finance_manager",
  "auditor",
  "data_entry_operator",
];

/** Roles that may open admin-only screens (Users & access). */
export const ADMIN_ROLES: Role[] = ["platform_admin", "org_admin"];
