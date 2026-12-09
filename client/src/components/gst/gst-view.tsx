"use client";

import { TriangleAlert } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { FySelect, NoYear, SELECT } from "@/components/masters/parts";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import {
  GST_TAB_LABEL,
  GST_TABS,
  isQuarterKey,
  pickPeriod,
  registerDirection,
  type GstParams,
} from "@/lib/gst";
import { useGstPeriods } from "@/lib/gst-queries";
import { isNoYear, statementRefusal } from "@/lib/masters";
import { cn } from "@/lib/utils";

import { ExceptionsBanner } from "./exceptions";
import { Gstr1Tab } from "./gstr1-tab";
import { Gstr3bTab } from "./gstr3b-tab";
import { RegisterTab } from "./register-tab";

const todayIso = () => new Date().toISOString().slice(0, 10);

/**
 * The GST page (plan 0018 C4): returns prepared from our own books. The FY,
 * period and tab live in the URL; the period list follows the company's filing
 * setting (months, or QRMP quarters) via `/gst/periods`.
 */
export function GstView({
  params,
  onChange,
  today = todayIso,
}: {
  params: GstParams;
  onChange: (next: GstParams) => void;
  today?: () => string;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const periods = useGstPeriods(params.fy || null);
  const list = periods.data?.periods ?? [];
  const period = pickPeriod(list, params.period, today());
  const set = (patch: Partial<GstParams>) => onChange({ ...params, ...patch });
  const dir = registerDirection(params.tab);

  const noYear =
    (years.data && years.data.length === 0) || isNoYear(periods.error);
  const refusal = statementRefusal(periods.error);

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear) body = <NoYear what="yet, so there is nothing to report" />;
  else if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show GST">
        {refusal}
      </EmptyPanel>
    );
  else if (periods.isError)
    body = <ErrorPanel what="the GST periods" onRetry={() => periods.refetch()} />;
  else if (periods.isLoading || !periods.data) body = <TableSkeleton rows={8} />;
  else if (!period)
    body = (
      <EmptyPanel icon={TriangleAlert} title="No periods">
        This financial year has no GST periods to report.
      </EmptyPanel>
    );
  else if (params.tab === "gstr1") body = <Gstr1Tab period={period} />;
  else if (params.tab === "gstr3b") body = <Gstr3bTab period={period} />;
  else if (dir)
    body = (
      <RegisterTab
        dir={dir}
        period={period}
        fy={params.fy}
        party={params.party}
        rate={params.rate}
        onFilter={(p) => set({ party: p.party ?? params.party, rate: p.rate ?? params.rate })}
      />
    );

  const fyValue = params.fy || "";
  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="GST"
        title={
          <>
            GST returns
            {periods.data && (
              <span
                data-frequency={periods.data.frequency}
                className="rounded-full bg-surface-muted px-2.5 py-0.5 font-sans text-[12px] font-semibold text-muted"
              >
                {periods.data.frequency === "quarterly"
                  ? "Quarterly (QRMP)"
                  : "Monthly"}
              </span>
            )}
          </>
        }
      >
        Prepared from posted vouchers in <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
        Nothing is sent to the GST portal.
      </BooksHeader>

      <div className="flex flex-wrap items-end gap-2 print:hidden">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={fyValue}
            // periods belong to a year: a new year starts from its default
            onChange={(fy) => set({ fy, period: "" })}
          />
        )}
        {list.length > 0 && (
          <select
            aria-label="Period"
            name="period"
            value={period}
            onChange={(e) => set({ period: e.target.value })}
            className={SELECT}
          >
            {list.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
            {/* a link to a month while quarterly (or the reverse) is still valid */}
            {period && !list.some((p) => p.key === period) && (
              <option value={period}>{period}</option>
            )}
          </select>
        )}
        {period && isQuarterKey(period) && (
          <span className="text-[12px] text-muted">Sums its three months</span>
        )}
      </div>

      {period && <ExceptionsBanner period={period} />}

      <div role="tablist" aria-label="GST views" className="flex gap-1 border-b border-border print:hidden">
        {GST_TABS.map((t) => (
          <button
            key={t}
            role="tab"
            type="button"
            aria-selected={params.tab === t}
            onClick={() => set({ tab: t })}
            className={cn(
              "-mb-px border-b-2 px-3.5 py-2 text-[13.5px] font-medium transition-colors",
              params.tab === t
                ? "border-brand text-brand"
                : "border-transparent text-muted hover:text-fg"
            )}
          >
            {GST_TAB_LABEL[t]}
          </button>
        ))}
      </div>

      <Card>{body}</Card>
    </div>
  );
}
