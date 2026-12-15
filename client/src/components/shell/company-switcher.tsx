"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronsUpDown, Plus } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/lib/auth/auth-context";
import type { CompanyRef } from "@/lib/api/auth-types";
import { canAddCompany } from "@/lib/auth/permissions";
import { useUI } from "@/lib/store/ui";
import { cn } from "@/lib/utils";

/**
 * The company to auto-select when none is active: the sole company of a
 * single-company org, else null (0 companies, or >1 → require an explicit pick).
 * Pure so the persist decision is unit-testable without rendering.
 */
export function autoPickCompanyId(
  companies: CompanyRef[],
  hasActive: boolean
): string | null {
  if (hasActive) return null;
  return companies.length === 1 ? companies[0].id : null;
}

/**
 * Active-company selector (F0.3). Lists the companies of the active org and
 * switches the session's active company via /session/active-company.
 *
 * An org-admin's membership is org-scoped (company_id NULL), so the session can
 * start with no active company. The <select> is controlled, so it needs a real
 * selected <option> for the empty state — without one the browser paints the
 * first company while the value stays "" and onChange never fires, leaving the
 * session with no persisted active company (upload 400s). So: a disabled
 * "Select a company…" placeholder when none is active, and — when the org has
 * exactly one company — auto-pick it so there is no needless click.
 *
 * Plan 0020: "+ Add company" under it for those allowed to, also when the org
 * has no company yet (the select is then left out).
 */
export function CompanySwitcher() {
  const { activeOrg, activeCompany, switchCompany } = useAuth();
  const [pending, setPending] = useState(false);

  const companies = activeOrg?.companies ?? [];
  const hasActive = !!activeCompany;

  async function onChange(id: string) {
    if (!id) return; // the disabled placeholder
    setPending(true);
    try {
      await switchCompany(id);
    } catch {
      toast.error("Couldn't switch company.");
    } finally {
      setPending(false);
    }
  }

  // Single-company org with nothing active yet: persist it once, silently.
  // (More than one company requires an explicit pick — no footgun.)
  const autoPicked = useRef(false);
  const soleId = autoPickCompanyId(companies, hasActive);
  useEffect(() => {
    if (!soleId || autoPicked.current) return;
    autoPicked.current = true;
    void onChange(soleId);
    // onChange is stable enough for this one-shot; deps cover the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [soleId]);

  const canAdd = canAddCompany(activeOrg);
  if (companies.length === 0 && !canAdd) return null;

  function openAdd() {
    // the mobile drawer would sit under the dialog
    useUI.getState().setSidebarOpen(false);
    useUI.getState().setAddCompanyOpen(true);
  }

  const picker = companies.length > 0 && (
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
          {!hasActive && (
            <option value="" disabled>
              Select a company…
            </option>
          )}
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

  return (
    <div className="space-y-1">
      {picker}
      {canAdd && (
        <button
          type="button"
          onClick={openAdd}
          className="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12.5px] font-semibold text-brand transition-colors hover:bg-brand-subtle"
        >
          <Plus className="size-3.5" /> Add company
        </button>
      )}
    </div>
  );
}
