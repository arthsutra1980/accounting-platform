"use client";

import { BooksHeader, Card, NoCompany } from "@/components/books/page-parts";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

import { CompaniesTab } from "./companies-tab";
import { CompanyTab } from "./company-tab";
import { OpeningTab } from "./opening-tab";
import { YearsTab } from "./years-tab";

export const SETTINGS_TABS = [
  { id: "company", label: "Company" },
  { id: "financial-years", label: "Financial years" },
  { id: "opening-balances", label: "Opening balances" },
  { id: "companies", label: "Companies" },
] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number]["id"];

/** `?tab=` → a known tab (anything else is Company). */
export const toSettingsTab = (raw: string | null | undefined): SettingsTab =>
  SETTINGS_TABS.find((t) => t.id === raw)?.id ?? "company";

/**
 * Settings → Company · Financial years · Opening balances (plan 0010) ·
 * Companies (plan 0020: the organization's, so it needs no active company).
 * Every role can read; each tab hides its edit controls by permission (the
 * server enforces them).
 */
export function SettingsView({
  tab,
  onTab,
}: {
  tab: SettingsTab;
  onTab: (tab: SettingsTab) => void;
}) {
  const { activeCompany } = useAuth();
  return (
    <div className="space-y-6">
      <BooksHeader eyebrow="Administration" title="Settings">
        The company profile, its financial years and opening balances for{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
      </BooksHeader>

      <div
        role="tablist"
        aria-label="Settings sections"
        className="flex flex-wrap gap-1 border-b border-border"
      >
        {SETTINGS_TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`panel-${t.id}`}
            onClick={() => onTab(t.id)}
            className={cn(
              "-mb-px border-b-2 px-3.5 py-2 text-[13.5px] font-medium transition-colors",
              tab === t.id
                ? "border-brand text-brand-subtle-fg"
                : "border-transparent text-muted hover:text-fg"
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "companies" ? (
          <CompaniesTab />
        ) : !activeCompany ? (
          <Card>
            <NoCompany />
          </Card>
        ) : tab === "company" ? (
          <CompanyTab />
        ) : tab === "financial-years" ? (
          <YearsTab />
        ) : (
          <OpeningTab />
        )}
      </div>
    </div>
  );
}
