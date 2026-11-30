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
  | "periods:manage";

// every role but the auditor may change documents (discard, re-queue, edit)
const MAKER: EngineAction[] = ["documents:write", "vouchers:write"];
const CHECKER: EngineAction[] = [...MAKER, "vouchers:post", "periods:manage"];

const ALLOWED: Record<Role, EngineAction[]> = {
  platform_admin: CHECKER,
  org_admin: CHECKER,
  ca_professional: CHECKER,
  business_owner: CHECKER,
  finance_manager: CHECKER,
  accountant: MAKER,
  data_entry_operator: MAKER,
  auditor: [],
};

export function can(role: Role | null | undefined, action: EngineAction) {
  return !role || (ALLOWED[role]?.includes(action) ?? true);
}
