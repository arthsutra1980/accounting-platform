"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Building2, Check, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { BooksReady } from "@/components/settings/books-hints";
import * as auth from "@/lib/api/auth";
import { ApiError } from "@/lib/api/errors";
import type { OrgType } from "@/lib/api/auth-types";
import type { CreatedFinancialYear } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

/** Current Indian financial year start (Apr 1). */
function defaultFyStart(): string {
  const now = new Date();
  const year = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${year}-04-01`;
}

type Step = "org" | "company" | "done";

export default function OnboardingPage() {
  const { isAuthenticated, isLoading, hasActiveOrg, refetchMe } = useAuth();
  const router = useRouter();

  const [step, setStep] = useState<Step>("org");
  const [orgName, setOrgName] = useState("");
  const [orgType, setOrgType] = useState<OrgType>("business");
  const [orgId, setOrgId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [year, setYear] = useState<CreatedFinancialYear | null>(null);

  const [company, setCompany] = useState({
    name: "",
    gstin: "",
    pan: "",
    fy_start: defaultFyStart(),
  });

  // guard: not signed in → login; already has an org → into the app (except
  // on the done step, which is shown once this setup has created one)
  const done = step === "done";
  useEffect(() => {
    if (isLoading) return;
    if (!isAuthenticated) router.replace("/login");
    else if (hasActiveOrg && !done) router.replace("/invoices");
  }, [isLoading, isAuthenticated, hasActiveOrg, done, router]);

  async function submitOrg(e: React.FormEvent) {
    e.preventDefault();
    if (!orgName.trim()) return;
    setBusy(true);
    try {
      const res = await auth.createOrg(orgName.trim(), orgType);
      setOrgId(res.org.id);
      setStep("company");
    } catch {
      toast.error("Couldn't create the organization. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function submitCompany(e: React.FormEvent) {
    e.preventDefault();
    if (!orgId || !company.name.trim()) return;
    setBusy(true);
    try {
      const res = await auth.createCompany(orgId, {
        name: company.name.trim(),
        gstin: company.gstin.trim().toUpperCase(),
        pan: company.pan.trim().toUpperCase(),
        fy_start: company.fy_start,
      });
      // K3 created the first financial year with the company
      setYear(res.financial_year);
      setStep("done");
      setBusy(false);
      await refetchMe();
      toast.success("You're all set up.");
    } catch (err) {
      // a curated 409/422 detail (e.g. the FY must start on the 1st) says why
      toast.error(
        err instanceof ApiError && typeof err.detail === "string"
          ? err.detail
          : "Couldn't create the company. Please check the details."
      );
      setBusy(false);
    }
  }

  if (isLoading || !isAuthenticated || (hasActiveOrg && !done)) {
    return (
      <div className="grid min-h-dvh place-items-center text-sm text-muted">
        Loading…
      </div>
    );
  }

  return (
    <div className="grid min-h-dvh place-items-center px-4 py-10">
      <div className="w-full max-w-[480px]">
        <div className="mb-6 flex items-center gap-3">
          <span
            className="grid size-9 place-items-center rounded-[9px] font-display text-[19px] font-semibold text-white shadow-[var(--shadow-card)]"
            style={{
              backgroundImage: "linear-gradient(135deg,#b85c38,#d68a5c)",
            }}
          >
            L
          </span>
          <span className="font-display text-[18px] font-semibold">
            Set up Ledgerline
          </span>
        </div>

        <Steps step={step} />

        <div className="rounded-[18px] border border-border bg-surface p-7 shadow-[var(--shadow-card)]">
          {done ? (
            <BooksReady
              year={year}
              onContinue={() => router.replace("/invoices")}
            />
          ) : step === "org" ? (
            <form onSubmit={submitOrg} className="space-y-4">
              <div>
                <h2 className="font-display text-[17px] font-semibold">
                  Create your organization
                </h2>
                <p className="mt-1 text-[13px] text-muted">
                  A CA firm manages many companies; a single business is one
                  company. You can add more companies later.
                </p>
              </div>
              <div>
                <span className="text-[12px] font-medium text-muted">
                  Account type
                </span>
                <div className="mt-1.5 flex gap-1.5 rounded-[10px] border border-border bg-surface-2 p-1">
                  {(
                    [
                      ["business", "A business"],
                      ["ca_firm", "A CA firm"],
                    ] as [OrgType, string][]
                  ).map(([val, label]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setOrgType(val)}
                      aria-pressed={orgType === val}
                      className={cn(
                        "flex-1 rounded-[7px] py-2 text-[13px] font-semibold transition-colors",
                        orgType === val
                          ? "bg-brand-subtle text-brand-subtle-fg"
                          : "text-muted hover:text-fg"
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mt-1.5 text-[12px] text-muted">
                  {orgType === "ca_firm"
                    ? "Manage many client companies under one firm."
                    : "A single company you keep books for."}
                </p>
              </div>
              <Field label="Organization name">
                <input
                  autoFocus
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  placeholder="e.g. Mehta &amp; Co, or Sunrise Electronics"
                  className={inputCls}
                  required
                />
              </Field>
              <SubmitBtn busy={busy} label="Continue" />
            </form>
          ) : (
            <form onSubmit={submitCompany} className="space-y-4">
              <div>
                <h2 className="font-display text-[17px] font-semibold">
                  Add your first company
                </h2>
                <p className="mt-1 text-[13px] text-muted">
                  Just the essentials to start — chart of accounts, opening
                  balances and stock come later in Masters.
                </p>
              </div>
              <Field label="Company / trade name">
                <input
                  autoFocus
                  value={company.name}
                  onChange={(e) =>
                    setCompany((c) => ({ ...c, name: e.target.value }))
                  }
                  placeholder="Sunrise Electronics Pvt Ltd"
                  className={inputCls}
                  required
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="GSTIN">
                  <input
                    value={company.gstin}
                    onChange={(e) =>
                      setCompany((c) => ({ ...c, gstin: e.target.value }))
                    }
                    placeholder="27AAAPL1234C1ZV"
                    maxLength={15}
                    className={cn(inputCls, "font-mono uppercase")}
                  />
                </Field>
                <Field label="PAN">
                  <input
                    value={company.pan}
                    onChange={(e) =>
                      setCompany((c) => ({ ...c, pan: e.target.value }))
                    }
                    placeholder="AAAPL1234C"
                    maxLength={10}
                    className={cn(inputCls, "font-mono uppercase")}
                  />
                </Field>
              </div>
              <Field label="Financial year starts">
                <input
                  type="date"
                  value={company.fy_start}
                  onChange={(e) =>
                    setCompany((c) => ({ ...c, fy_start: e.target.value }))
                  }
                  className={inputCls}
                  required
                />
              </Field>
              <SubmitBtn busy={busy} label="Finish setup" />
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

const inputCls =
  "mt-1.5 w-full rounded-[9px] border border-border bg-surface px-3 py-2.5 text-[14px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint";

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="text-[12px] font-medium text-muted">{label}</span>
      {children}
    </label>
  );
}

function SubmitBtn({ busy, label }: { busy: boolean; label: string }) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="mt-2 flex w-full items-center justify-center gap-2 rounded-[10px] bg-brand py-3 text-[14.5px] font-semibold text-brand-fg shadow-[var(--shadow-card)] hover:bg-brand-hover disabled:opacity-60"
    >
      {busy && <Loader2 className="size-4 animate-spin" />}
      {label}
    </button>
  );
}

function Steps({ step }: { step: Step }) {
  const items: { key: Step; label: string }[] = [
    { key: "org", label: "Organization" },
    { key: "company", label: "First company" },
    { key: "done", label: "Books" },
  ];
  const activeIdx = items.findIndex((i) => i.key === step);
  return (
    <div className="mb-4 flex items-center gap-2">
      {items.map((it, i) => {
        const done = i < activeIdx;
        const active = i === activeIdx;
        return (
          <div key={it.key} className="flex flex-1 items-center gap-2">
            <span
              className={cn(
                "grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold",
                done
                  ? "bg-success-bg text-success-fg"
                  : active
                    ? "bg-brand text-brand-fg"
                    : "bg-surface-2 text-muted-2"
              )}
            >
              {done ? <Check className="size-3.5" /> : i + 1}
            </span>
            <span
              className={cn(
                "text-[12.5px]",
                active ? "font-semibold text-fg" : "text-muted"
              )}
            >
              {it.label}
            </span>
            {i < items.length - 1 && (
              <span className="mx-1 h-px flex-1 bg-border" />
            )}
          </div>
        );
      })}
      <Building2 className="size-4 text-muted-2" />
    </div>
  );
}
