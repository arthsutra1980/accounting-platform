"use client";

import Link from "next/link";

import { EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { SELECT, TH, THEAD_ROW } from "@/components/masters/parts";
import { Button } from "@/components/ui/button";
import {
  RECON_FLAGS,
  reconRunXlsxUrl,
  type ReconHeads,
  type GstReconLine,
  type ReconResult,
} from "@/lib/api";
import { fmtMoney } from "@/lib/gst";
import {
  flagLabel,
  HEAD_KEYS,
  isNonZero,
  linesTotals,
  MATCH_KIND_LABEL,
  OUTCOME_LABEL,
  OUTCOME_TABS,
  OUTCOME_TONE,
  outcomeCount,
  PAGE_SIZE,
  reconRefusal,
  stateLabel,
  type ReconParams,
} from "@/lib/gst-recon";
import { useReconRun } from "@/lib/gst-recon-queries";
import { cn, formatDisplayDate } from "@/lib/utils";
import { TriangleAlert } from "lucide-react";
import { useState } from "react";

import { XlsxLink } from "../parts";
import { ResultActions } from "./result-actions";
import { SummaryCards } from "./summary-cards";

const TONE = {
  good: "bg-success-bg text-success-fg",
  warn: "bg-warning-bg text-warning-fg",
  bad: "bg-danger-bg text-danger-fg",
  info: "bg-brand-subtle text-brand-subtle-fg",
};
const date = (iso?: string | null) => (iso ? formatDisplayDate(iso) || iso : "—");
const COLS = ["taxable", ...HEAD_KEYS] as const;
const COL_LABEL = { taxable: "Taxable", igst: "IGST", cgst: "CGST", sgst: "SGST", cess: "Cess" };

/** One amount column of a row: portal and books figures, and the difference. */
function Amount({
  portal,
  book,
  diff,
}: {
  portal?: string;
  book?: string;
  diff?: string;
}) {
  return (
    <td className="tabular px-3 py-2 text-right whitespace-nowrap align-top">
      <div data-portal className="text-muted">{portal === undefined ? "—" : fmtMoney(portal)}</div>
      <div data-book>{book === undefined ? "—" : fmtMoney(book)}</div>
      {isNonZero(diff) && (
        <div data-diff className="font-semibold text-danger-fg">Δ {fmtMoney(diff)}</div>
      )}
    </td>
  );
}

function Row({
  runId,
  r,
  canWrite,
  onError,
}: {
  runId: string;
  r: ReconResult;
  canWrite: boolean;
  onError: (m: string | null) => void;
}) {
  const p = linesTotals(r.portal?.lines as GstReconLine[] | undefined);
  const b = linesTotals(r.book?.lines as GstReconLine[] | undefined);
  const name = r.portal?.supplier_name ?? r.book?.party_name ?? "—";
  const gstin = r.portal?.supplier_gstin ?? r.book?.gstin ?? "";
  return (
    <tr data-result={r.id} data-outcome={r.outcome} className="border-b border-line-soft align-top">
      <td className="px-3 py-2">
        <div className="font-medium">{name}</div>
        <div className="text-[12px] text-muted">{gstin}</div>
      </td>
      <td className="px-3 py-2">
        <div data-portal className="text-muted">
          {r.portal ? `${r.portal.doc_no ?? "—"} · ${date(r.portal.doc_date)}` : "—"}
        </div>
        <div data-book>
          {r.book ? (
            <>
              <Link
                href={`/books/vouchers/${r.book.voucher_id}`}
                className="font-medium text-brand hover:underline"
              >
                {r.book.number ?? "Voucher"}
              </Link>{" "}
              · {r.book.invoice_no ?? "—"} · {date(r.book.date)}
              {r.book.reverse_charge && (
                <span
                  data-book-rcm
                  title="Booked under reverse charge"
                  className="ml-1.5 rounded-full bg-brand-subtle px-1.5 py-0.5 text-[11px] font-medium text-brand-subtle-fg"
                >
                  RCM
                </span>
              )}
            </>
          ) : (
            "—"
          )}
        </div>
      </td>
      {COLS.map((k) => (
        <Amount key={k} portal={p?.[k]} book={b?.[k]} diff={(r.diffs as ReconHeads & { taxable?: string } | null)?.[k]} />
      ))}
      <td className="px-3 py-2">
        <span
          data-pill={r.outcome}
          className={cn("rounded-full px-2 py-0.5 text-[12px] font-semibold", TONE[OUTCOME_TONE[r.outcome]])}
        >
          {OUTCOME_LABEL[r.outcome]}
        </span>
        {r.match_kind && (
          <div className="mt-1 text-[11.5px] text-muted">{MATCH_KIND_LABEL[r.match_kind] ?? r.match_kind}</div>
        )}
        {r.flags.length > 0 && (
          <div data-flags className="mt-1 flex flex-wrap gap-1">
            {r.flags.map((f) => (
              <span key={f} data-flag={f} className="rounded-full bg-surface-muted px-2 py-0.5 text-[11px] text-muted">
                {flagLabel(f)}
              </span>
            ))}
          </div>
        )}
      </td>
      <td data-state className="px-3 py-2 whitespace-nowrap">{stateLabel(r.state)}</td>
      <td className="px-3 py-2">
        {canWrite && <ResultActions runId={runId} result={r} onError={onError} />}
      </td>
    </tr>
  );
}

/** One run: ITC summary cards, outcome tabs, filters and the results table. */
export function RunView({
  runId,
  params,
  onChange,
  canWrite,
}: {
  runId: string;
  params: ReconParams;
  onChange: (next: Partial<ReconParams>) => void;
  canWrite: boolean;
}) {
  const [qText, setQText] = useState(params.q);
  const [actionError, setActionError] = useState<string | null>(null);
  const q = useReconRun(runId, {
    outcome: params.outcome,
    flag: params.flag,
    q: params.q,
    page: params.page,
    pageSize: PAGE_SIZE,
  });
  const refusal = reconRefusal(q.error);
  if (refusal)
    return (
      <EmptyPanel icon={TriangleAlert} title="Can't show this run">
        {refusal}
      </EmptyPanel>
    );
  if (q.isError) return <ErrorPanel what="the reconciliation run" onRetry={() => q.refetch()} />;
  if (q.isLoading || !q.data) return <TableSkeleton rows={6} />;

  const { run, summary, results } = q.data;
  const pages = Math.max(1, Math.ceil(results.total / PAGE_SIZE));
  const counts = run.counts;
  const total =
    counts?.total ??
    (OUTCOME_TABS.every((o) => counts?.[o] !== undefined)
      ? OUTCOME_TABS.reduce((n, o) => n + (counts?.[o] ?? 0), 0)
      : undefined);
  const tab = (value: typeof params.outcome, label: string, n: number | undefined) => (
    <button
      key={value || "all"}
      role="tab"
      type="button"
      aria-selected={params.outcome === value}
      onClick={() => onChange({ outcome: value, page: 1 })}
      className={cn(
        "-mb-px border-b-2 px-3 py-2 text-[13px] font-medium transition-colors",
        params.outcome === value
          ? "border-brand text-brand"
          : "border-transparent text-muted hover:text-fg"
      )}
    >
      {label}
      {n !== undefined && <span data-count className="ml-1.5 text-[12px] opacity-80">{n}</span>}
    </button>
  );

  return (
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-muted">
          <b className="text-fg">{run.file_name}</b> · tolerance{" "}
          {run.config?.tolerance !== undefined ? `₹${run.config.tolerance}` : "default"}
          {run.counts?.unreadable ? ` · ${run.counts.unreadable} unreadable row(s) in the file` : ""}
        </p>
        <XlsxLink href={reconRunXlsxUrl(run.id)} label="Results Excel" />
      </div>
      <SummaryCards summary={summary} />

      <div role="tablist" aria-label="Outcomes" className="flex flex-wrap gap-1 border-b border-border">
        {tab("", "All", total)}
        {OUTCOME_TABS.map((o) => tab(o, OUTCOME_LABEL[o], outcomeCount(counts, o)))}
      </div>

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          onChange({ q: qText.trim(), page: 1 });
        }}
      >
        <select
          aria-label="Flag"
          name="flag"
          value={params.flag}
          onChange={(e) => onChange({ flag: e.target.value, page: 1 })}
          className={SELECT}
        >
          <option value="">All flags</option>
          {RECON_FLAGS.map((f) => (
            <option key={f} value={f}>{flagLabel(f)}</option>
          ))}
        </select>
        <input
          aria-label="Search"
          name="q"
          value={qText}
          onChange={(e) => setQText(e.target.value)}
          placeholder="Supplier, GSTIN or invoice no."
          className="h-9 w-64 rounded-lg border border-border bg-surface px-3 text-[13px]"
        />
        <Button type="submit" variant="outline" size="sm">Search</Button>
      </form>

      {actionError && (
        <p role="alert" data-action-error className="rounded-lg bg-danger-bg px-3 py-2 text-[13px] text-danger-fg">
          {actionError}
        </p>
      )}

      {results.items.length === 0 ? (
        <p data-no-results className="py-6 text-center text-[13px] text-muted">Nothing here.</p>
      ) : (
        <div className="overflow-x-auto">
          <p className="mb-1 text-[12px] text-muted">
            Each amount shows the portal figure (grey), then the books figure; Δ is the difference.
          </p>
          <table className="w-full text-[13px]" aria-label="Reconciliation results">
            <thead>
              <tr className={THEAD_ROW}>
                <th className={cn(TH, "px-3")}>Supplier</th>
                <th className={cn(TH, "px-3")}>Portal / books doc</th>
                {COLS.map((k) => (
                  <th key={k} className={cn(TH, "px-3 text-right")}>{COL_LABEL[k]}</th>
                ))}
                <th className={cn(TH, "px-3")}>Outcome</th>
                <th className={cn(TH, "px-3")}>State</th>
                <th className={cn(TH, "px-3")}>{canWrite ? "Actions" : ""}</th>
              </tr>
            </thead>
            <tbody>
              {results.items.map((r) => (
                <Row key={r.id} runId={runId} r={r} canWrite={canWrite} onError={setActionError} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {pages > 1 && (
        <div data-pager className="flex items-center justify-end gap-2 text-[13px]">
          <Button variant="outline" size="sm" disabled={params.page <= 1} onClick={() => onChange({ page: params.page - 1 })}>
            Previous
          </Button>
          <span>Page {params.page} of {pages}</span>
          <Button variant="outline" size="sm" disabled={params.page >= pages} onClick={() => onChange({ page: params.page + 1 })}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}
