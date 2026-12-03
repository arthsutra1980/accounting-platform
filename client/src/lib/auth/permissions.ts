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
const ADMIN: EngineAction[] = [...CHECKER, "fy:finalize", "org:manage"];

const ALLOWED: Record<Role, EngineAction[]> = {
  platform_admin: ADMIN,
  org_admin: ADMIN,
  ca_professional: [...CHECKER, "fy:finalize"],
  business_owner: CHECKER,
  finance_manager: CHECKER,
  accountant: [...MAKER, "masters:write", "stock:write"],
  data_entry_operator: [...MAKER, "stock:write"],
  auditor: ["reports:read"],
};

export function can(role: Role | null | undefined, action: EngineAction) {
  return !role || (ALLOWED[role]?.includes(action) ?? true);
}
