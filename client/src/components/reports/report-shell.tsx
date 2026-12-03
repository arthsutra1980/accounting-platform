"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { Download, Printer, TriangleAlert } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { FySelect, NoYear, SELECT } from "@/components/masters/parts";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import { isNoYear, statementRefusal } from "@/lib/masters";
import { cn, formatDisplayDate } from "@/lib/utils";

type DateKey = "from" | "to" | "as_of";

/** What every report response says about the year and dates it resolved. */
type Resolved = { fy_id: string } & Partial<Record<DateKey, string>>;

const show = (iso: string) => formatDisplayDate(iso) || iso;

/**
 * The frame shared by the reports: header with Print / CSV, FY + date filters
 * (the caller keeps `params` in the URL), and the states — no company, no year,
 * the server's refusal (422), unknown year (404), error and loading. `children`
 * renders only a report the server sent.
 */
export function ReportShell<P extends { fy: string }, T extends Resolved>({
  title,
  badge,
  description,
  what,
  params,
  onChange,
  dates,
  resetOnChange,
  clearPatch,
  onClear,
  filters,
  report,
  onCsv,
  csvBusy = false,
  notice,
  children,
}: {
  title: string;
  badge?: (data: T) => React.ReactNode;
  description?: React.ReactNode;
  /** "the day book" — used in the states */
  what: string;
  params: P;
  onChange: (next: P) => void;
  dates: { key: DateKey & keyof P; label: string }[];
  /** applied when the year or a date changes (e.g. back to page 1) */
  resetOnChange?: Partial<P>;
  /** what Clear resets besides the dates */
  clearPatch?: Partial<P>;
  onClear?: () => void;
  /** the report's own filters, between the dates and Clear */
  filters?: React.ReactNode;
  report: UseQueryResult<T>;
  onCsv: (data: T) => void;
  csvBusy?: boolean;
  /** a message under the filters (e.g. why an export was refused) */
  notice?: React.ReactNode;
  children: (data: T) => React.ReactNode;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const data = activeCompany && !report.isError ? report.data : undefined;
  const fyValue = params.fy || (data?.fy_id ?? "");
  const year = years.data?.find((y) => y.id === fyValue);
  const value = (key: DateKey & keyof P) =>
    (params[key] as string) || data?.[key] || "";
  const noDates = Object.fromEntries(
    dates.map((d) => [d.key, ""])
  ) as Partial<P>;
  const set = (patch: Partial<P>) =>
    onChange({ ...params, ...resetOnChange, ...patch });

  const noYear =
    (years.data && years.data.length === 0) || isNoYear(report.error);
  const refusal = statementRefusal(report.error);
  const status = (report.error as { status?: number } | null)?.status;

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear) body = <NoYear what="yet, so there is nothing to report" />;
  else if (refusal && status === 404)
    body = (
      <EmptyPanel
        icon={TriangleAlert}
        title={refusal}
        action={
          <Button
            variant="outline"
            size="sm"
            onClick={() => set({ ...noDates, fy: "" } as Partial<P>)}
          >
            Show the current year
          </Button>
        }
      >
        The year in this link isn’t available for this company.
      </EmptyPanel>
    );
  else if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title={`Can't show ${what}`}>
        {refusal}
      </EmptyPanel>
    );
  else if (report.isError)
    body = <ErrorPanel what={what} onRetry={() => report.refetch()} />;
  else if (report.isLoading || !data) body = <TableSkeleton rows={8} />;
  else body = children(data);

  return (
    <div className="space-y-5">
      <BooksHeader
        title={
          <>
            {title}
            {data && badge?.(data)}
          </>
        }
        aside={
          <div className="flex gap-2 print:hidden">
            <Button
              variant="outline"
              size="sm"
              disabled={!data}
              onClick={() => window.print()}
            >
              <Printer className="size-4" /> Print
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={!data || csvBusy}
              onClick={() => data && onCsv(data)}
            >
              <Download className="size-4" />{" "}
              {csvBusy ? "Exporting…" : "Excel/CSV"}
            </Button>
          </div>
        }
      >
        {description}
      </BooksHeader>

      {/* on paper the filters are replaced by what they resolved to */}
      {data && (
        <p data-print-scope className="hidden text-[13px] print:block">
          <b>{activeCompany?.name}</b>
          {year ? ` · ${year.label}` : ""}
          {" · "}
          {dates.length === 1
            ? `${dates[0].label} ${show(value(dates[0].key))}`
            : dates.map((d) => show(value(d.key))).join(" to ")}
        </p>
      )}

      <div className="flex flex-wrap items-end gap-2 print:hidden">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={fyValue}
            // dates belong to a year: a new year starts from its defaults
            onChange={(fy) => set({ ...noDates, fy } as Partial<P>)}
          />
        )}
        {dates.map((d) => (
          <label key={d.key} className="text-[12px] font-medium text-muted">
            {d.label}
            <input
              type="date"
              name={d.key}
              value={value(d.key)}
              min={year?.start_date}
              max={year?.end_date}
              onChange={(e) => set({ [d.key]: e.target.value } as Partial<P>)}
              className={cn(SELECT, "ml-1.5 font-normal")}
            />
          </label>
        ))}
        {filters}
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            onClear?.();
            set({ ...noDates, ...clearPatch });
          }}
        >
          Clear
        </Button>
      </div>

      {notice}

      <Card>{body}</Card>
    </div>
  );
}
