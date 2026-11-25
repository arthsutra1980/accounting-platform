"use client";

import { useState } from "react";
import { ChevronsUpDown } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

/**
 * Active-organization selector (F0.3). A person may hold memberships across
 * multiple orgs (CA firm + own business); switching sets the session's active
 * org via /session/active-org, which also resets the active company.
 * Hidden when the user belongs to a single org (nothing to switch).
 */
export function OrgSwitcher() {
  const { orgs, activeOrg, switchOrg } = useAuth();
  const [pending, setPending] = useState(false);

  if (orgs.length <= 1) return null;

  async function onChange(id: string) {
    setPending(true);
    try {
      await switchOrg(id);
    } catch {
      toast.error("Couldn't switch organization.");
    } finally {
      setPending(false);
    }
  }

  return (
    <label className="block">
      <span className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.04em] text-muted-2">
        Organization
      </span>
      <div className="relative">
        <select
          aria-label="Active organization"
          value={activeOrg?.id ?? ""}
          disabled={pending}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            "h-9 w-full appearance-none rounded-lg border border-border bg-surface pl-2.5 pr-8 text-[12.5px] font-semibold text-fg",
            "focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-tint",
            "disabled:opacity-60"
          )}
        >
          {orgs.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </select>
        <ChevronsUpDown className="pointer-events-none absolute right-2 top-1/2 size-4 -translate-y-1/2 text-muted-2" />
      </div>
    </label>
  );
}
