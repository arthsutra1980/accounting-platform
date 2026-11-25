"use client";

import { useState } from "react";
import { ChevronsUpDown } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

/**
 * Active-company selector (F0.3). Lists the companies of the active org and
 * switches the session's active company via /session/active-company.
 */
export function CompanySwitcher() {
  const { activeOrg, activeCompany, switchCompany } = useAuth();
  const [pending, setPending] = useState(false);

  const companies = activeOrg?.companies ?? [];
  if (companies.length === 0) return null;

  async function onChange(id: string) {
    setPending(true);
    try {
      await switchCompany(id);
    } catch {
      toast.error("Couldn't switch company.");
    } finally {
      setPending(false);
    }
  }

  return (
    <label className="block">
      <span className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.04em] text-muted-2">
        Active company
      </span>
      <div className="relative">
        <select
          aria-label="Active company"
          value={activeCompany?.id ?? ""}
          disabled={pending}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            "h-9 w-full appearance-none rounded-lg border border-border bg-surface pl-2.5 pr-8 text-[12.5px] font-semibold text-fg",
            "focus-visible:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-tint",
            "disabled:opacity-60"
          )}
        >
          {companies.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <ChevronsUpDown className="pointer-events-none absolute right-2 top-1/2 size-4 -translate-y-1/2 text-muted-2" />
      </div>
    </label>
  );
}
