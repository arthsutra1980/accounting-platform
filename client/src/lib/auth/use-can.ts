"use client";

import { useAuth } from "@/lib/auth/auth-context";
import { can, type EngineAction } from "@/lib/auth/permissions";

/** `can()` for the caller's role in the active company (else the org role). */
export function useCan(action: EngineAction): boolean {
  const { activeCompany, activeOrg } = useAuth();
  return can(activeCompany?.role ?? activeOrg?.role, action);
}
