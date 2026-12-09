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
import { useCan } from "@/lib/auth/use-can";
import { useFinancialYears } from "@/lib/books-queries";
import { isQuarterKey, pickPeriod } from "@/lib/gst";
import { useGstPeriods } from "@/lib/gst-queries";
import { type ReconParams } from "@/lib/gst-recon";
import { useReconRuns } from "@/lib/gst-recon-queries";
import { isNoYear, statementRefusal } from "@/lib/masters";

import { RunView } from "./run-view";
import { RunsList } from "./runs-list";
import { UploadForm } from "./upload-form";

const todayIso = () => new Date().toISOString().slice(0, 10);

const H2 = "border-b border-border px-4 py-3 text-[14px] font-semibold";

/**
 * Reconciliation (plan 0018 D5): upload a portal file for a GST period, review
 * the saved runs. Period, run and filters live in the URL.
 */
export function ReconView({
  params,
  onChange,
  today = todayIso,
}: {
  params: ReconParams;
  onChange: (next: ReconParams) => void;
  today?: () => string;
}) {
  const { activeCompany } = useAuth();
  const canWrite = useCan("vouchers:write");
  const years = useFinancialYears();
  const periods = useGstPeriods(params.fy || null);
  const list = periods.data?.periods ?? [];
  const period = pickPeriod(list, params.period, today());
  const runs = useReconRuns(period);
  const set = (patch: Partial<ReconParams>) => onChange({ ...params, ...patch });
  // a different period or filter starts a fresh view; the run follows the newest by default
  const runList = runs.data ?? [];
  const runId =
    params.run && runList.some((r) => r.id === params.run)
      ? params.run
      : params.run && !runs.data
        ? params.run
        : (runList[0]?.id ?? "");

  const noYear = (years.data && years.data.length === 0) || isNoYear(periods.error);
  const refusal = statementRefusal(periods.error);

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear) body = <NoYear what="yet, so there is nothing to reconcile" />;
  else if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show reconciliation">
        {refusal}
      </EmptyPanel>
    );
  else if (periods.isError)
    body = <ErrorPanel what="the GST periods" onRetry={() => periods.refetch()} />;
  else if (periods.isLoading || !periods.data) body = <TableSkeleton rows={6} />;
  else if (!period)
    body = (
      <EmptyPanel icon={TriangleAlert} title="No periods">
        This financial year has no GST periods.
      </EmptyPanel>
    );
  else
    body = (
      <div className="divide-y divide-border">
        {canWrite ? (
          <section data-section="upload">
            <h2 className={H2}>Upload a portal file</h2>
            <UploadForm
              period={period}
              onCreated={(run) =>
                set({ run: run.id, outcome: "", flag: "", q: "", page: 1 })
              }
            />
          </section>
        ) : (
          <p data-read-only className="px-4 py-3 text-[13px] text-muted">
            Your role can view reconciliations but not upload files or act on results.
          </p>
        )}
        <section data-section="runs">
          <h2 className={H2}>Runs for this period</h2>
          {runs.isError ? (
            <ErrorPanel what="the runs" onRetry={() => runs.refetch()} />
          ) : runs.isLoading || !runs.data ? (
            <TableSkeleton rows={2} />
          ) : (
            <RunsList
              runs={runList}
              selected={runId}
              onSelect={(id) => set({ run: id, outcome: "", flag: "", q: "", page: 1 })}
            />
          )}
        </section>
        {runId && (
          <section data-section="run">
            <h2 className={H2}>Results</h2>
            <RunView
              key={runId}
              runId={runId}
              params={params}
              canWrite={canWrite}
              onChange={(patch) => set({ ...patch })}
            />
          </section>
        )}
      </div>
    );

  return (
    <div className="space-y-5">
      <BooksHeader eyebrow="GST" title="Reconciliation">
        Match purchases booked in <b className="text-fg">{activeCompany?.name ?? "this company"}</b> against
        the GST portal&apos;s supplier data. Every upload is saved as a run; nothing is sent to the portal.
      </BooksHeader>

      <div className="flex flex-wrap items-end gap-2 print:hidden">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={params.fy || ""}
            onChange={(fy) => onChange({ ...params, fy, period: "", run: "", outcome: "", flag: "", q: "", page: 1 })}
          />
        )}
        {list.length > 0 && (
          <select
            aria-label="Period"
            name="period"
            value={period}
            onChange={(e) =>
              set({ period: e.target.value, run: "", outcome: "", flag: "", q: "", page: 1 })
            }
            className={SELECT}
          >
            {list.map((p) => (
              <option key={p.key} value={p.key}>{p.label}</option>
            ))}
            {period && !list.some((p) => p.key === period) && (
              <option value={period}>{period}</option>
            )}
          </select>
        )}
        {period && isQuarterKey(period) && (
          <span className="text-[12px] text-muted">Quarter: upload covers its three months</span>
        )}
      </div>

      <Card>{body}</Card>
    </div>
  );
}
