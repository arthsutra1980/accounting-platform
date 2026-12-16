/**
 * UI mirror of the engine's role → permission map (backend `services/authz.py`),
 * used only to hide actions a role can't perform. The server enforces access;
 * an unknown role is allowed through and left to the server's 403.
 */
import type { Role } from "@/lib/api/auth-types";

export type EngineAction =
  | "documents:write"
  | "vouchers:write"
  | "vouchers:post"
  | "periods:manage"
  | "fy:finalize"
  | "org:manage"
  // plan 0020: add a company to the organization (org-wide memberships only)
  | "companies:create"
  // plan 0021: document-retention setting (org-wide memberships only)
  | "retention:manage"
  | "masters:write"
  // plan 0014: Day Book, Profit & Loss, Balance Sheet
  | "reports:read"
  // plan 0012b: create stock items + add a mapping to a line that has none
  | "stock:write";

// every role but the auditor may change documents (discard, re-queue, edit)
const MAKER: EngineAction[] = [
  "documents:write",
  "vouchers:write",
  "reports:read",
];
// masters:write (plan 0011 M10): accountant and above; never the data-entry
// operator or the auditor (mockup: clerks read Masters only)
const CHECKER: EngineAction[] = [
  ...MAKER,
  "vouchers:post",
  "periods:manage",
  "masters:write",
  "stock:write",
];
// fy:finalize sits outside CHECKER (ADR-0025 #6: CA/Admin only)
const ADMIN: EngineAction[] = [
  ...CHECKER,
  "fy:finalize",
  "org:manage",
  "companies:create",
  "retention:manage",
];

const ALLOWED: Record<Role, EngineAction[]> = {
  platform_admin: ADMIN,
  org_admin: ADMIN,
  ca_professional: [...CHECKER, "fy:finalize"],
  business_owner: [...CHECKER, "companies:create", "retention:manage"],
  finance_manager: CHECKER,
  accountant: [...MAKER, "masters:write", "stock:write"],
  data_entry_operator: [...MAKER, "stock:write"],
  auditor: ["reports:read"],
};

export function can(role: Role | null | undefined, action: EngineAction) {
  return !role || (ALLOWED[role]?.includes(action) ?? true);
}

/**
 * Whether to offer "Add company". Only an org-wide membership counts, so a null
 * org role (someone granted single companies) is a no — never bare `can()`,
 * which lets an unknown role through.
 */
export function canAddCompany(
  activeOrg: { role: Role | null } | null | undefined
) {
  return activeOrg?.role != null && can(activeOrg.role, "companies:create");
}

/**
 * Whether the user may change document retention (plan 0021). Org-wide
 * memberships only, like `canAddCompany`: a null org role is a no.
 */
export function canManageRetention(
  activeOrg: { role: Role | null } | null | undefined
) {
  return activeOrg?.role != null && can(activeOrg.role, "retention:manage");
}
