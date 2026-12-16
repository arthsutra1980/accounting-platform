"use client";

import { useState } from "react";
import { Loader2, Plus } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import type { CompanyRef } from "@/lib/api/auth-types";
import { useAuth } from "@/lib/auth/auth-context";
import { canAddCompany } from "@/lib/auth/permissions";
import { FILING_FREQUENCIES } from "@/lib/settings";
import { STATE_CODES } from "@/lib/states";
import { useUI } from "@/lib/store/ui";

import { Panel } from "./parts";
import { OrgRetentionDefault } from "./retention-card";

const stateLabel = (code?: string) =>
  code ? `${code} · ${STATE_CODES[code] ?? ""}` : "—";

/** An Unregistered company files no GST return, so it has no frequency. */
function filingLabel(c: CompanyRef) {
  if (c.registration_type === "Unregistered") return "—";
  return (
    FILING_FREQUENCIES.find((f) => f.value === c.gst_filing_frequency)?.label ??
    "—"
  );
}

/** Plan 0020: the organization's companies the caller can open. */
export function CompaniesTab() {
  const { activeOrg, activeCompany, switchCompany } = useAuth();
  const [switching, setSwitching] = useState<string | null>(null);
  const companies = activeOrg?.companies ?? [];

  async function switchTo(id: string) {
    setSwitching(id);
    try {
      await switchCompany(id);
    } catch {
      toast.error("Couldn't switch company.");
    } finally {
      setSwitching(null);
    }
  }

  return (
    <>
    <OrgRetentionDefault />
    <Panel
      title="Companies"
      aside={
        canAddCompany(activeOrg) ? (
          <Button
            size="sm"
            onClick={() => useUI.getState().setAddCompanyOpen(true)}
          >
            <Plus className="size-3.5" /> Add company
          </Button>
        ) : null
      }
    >
      {companies.length === 0 ? (
        <p className="text-[13px] text-muted">No companies yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-[13.5px]">
            <thead>
              <tr className="border-b border-border text-[12px] text-muted">
                {["Name", "GSTIN", "State", "Registration", "GST filing"].map(
                  (h) => (
                    <th key={h} scope="col" className="py-2 pr-4 font-medium">
                      {h}
                    </th>
                  )
                )}
                <th scope="col">
                  <span className="sr-only">Switch</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {companies.map((c) => (
                <tr
                  key={c.id}
                  className="border-b border-line-soft last:border-0"
                >
                  <td className="py-2.5 pr-4 font-medium text-fg">{c.name}</td>
                  <td className="py-2.5 pr-4 font-mono text-[12.5px]">
                    {c.gstin || "Unregistered"}
                  </td>
                  <td className="py-2.5 pr-4">{stateLabel(c.state_code)}</td>
                  <td className="py-2.5 pr-4">{c.registration_type || "—"}</td>
                  <td className="py-2.5 pr-4">{filingLabel(c)}</td>
                  <td className="py-2.5 text-right">
                    {c.id === activeCompany?.id ? (
                      <span className="rounded-full bg-success-bg px-2.5 py-0.5 text-[11.5px] font-semibold text-success-fg">
                        Current
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={switching !== null}
                        onClick={() => switchTo(c.id)}
                      >
                        {switching === c.id && (
                          <Loader2 className="size-4 animate-spin" />
                        )}
                        Switch to
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
    </>
  );
}
