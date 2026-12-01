"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ListTree } from "lucide-react";

import { Amount } from "@/components/books/amount";
import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import type { ChartLedger, LedgerNature } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import {
  filterChart,
  isNoYear,
  NATURE_CHIPS,
  NATURE_LABEL,
  statementHref,
} from "@/lib/masters";
import { useChartOfAccounts } from "@/lib/masters-queries";
import { cn } from "@/lib/utils";

import { FySelect, Net, NoYear, PILL, SearchBox, TH, THEAD_ROW } from "./parts";

/** Mockup: Asset/Expense pills in the Dr colour, the rest in Cr. */
export function NaturePill({ nature }: { nature: LedgerNature }) {
  const dr = nature === "asset" || nature === "expense";
  return (
    <span
      className={cn(PILL, dr ? "bg-dr-soft text-dr" : "bg-cr-soft text-cr")}
    >
      {NATURE_LABEL[nature] ?? nature}
    </span>
  );
}

/**
 * Chart of accounts (M1): every ledger with its group, nature and the
 * server's opening/closing nets for a FY. `renderActions` (FE3) adds the
 * per-row controls and `headerActions` the "＋ New ledger" button.
 */
export function ChartOfAccountsView({
  renderActions,
  headerActions,
}: {
  renderActions?: (ledger: ChartLedger) => React.ReactNode;
  headerActions?: React.ReactNode;
}) {
  const router = useRouter();
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const [fy, setFy] = useState("");
  const [nature, setNature] = useState<LedgerNature | "all">("all");
  const [query, setQuery] = useState("");
  const chart = useChartOfAccounts(fy || null);

  const noYear =
    (years.data && years.data.length === 0) || isNoYear(chart.error);
  const rows = chart.data ? filterChart(chart.data.ledgers, nature, query) : [];
  const fyId = chart.data?.fy_id ?? null;

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear)
    body = <NoYear what="yet, so there are no balances to show" />;
  else if (chart.isError)
    body = (
      <ErrorPanel what="the chart of accounts" onRetry={() => chart.refetch()} />
    );
  else if (chart.isLoading || !chart.data) body = <TableSkeleton rows={8} />;
  else if (rows.length === 0)
    body = (
      <EmptyPanel icon={ListTree} title="No ledgers match">
        Try another nature or clear the search.
      </EmptyPanel>
    );
  else
    body = (
      <div className="overflow-x-auto">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className={THEAD_ROW}>
              <th className={TH}>Ledger</th>
              <th className={TH}>Group</th>
              <th className={TH}>Nature</th>
              <th className={cn(TH, "text-right")}>Opening</th>
              <th className={cn(TH, "text-right")}>Closing</th>
              {renderActions && (
                <th className={TH}>
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((l) => {
              const href = statementHref(l.id, { fy: fyId });
              return (
                <tr
                  key={l.id}
                  data-ledger={l.id}
                  onClick={() => router.push(href)}
                  className="cursor-pointer border-b border-line-soft last:border-0 hover:bg-surface-muted"
                >
                  <td className="px-4 py-2.5">
                    <Link
                      href={href}
                      onClick={(e) => e.stopPropagation()}
                      className="font-medium text-fg hover:text-brand"
                    >
                      {l.name}
                    </Link>
                    {l.is_system && (
                      <span className="ml-2 text-[11px] text-muted-2">
                        System
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-[12.5px] text-muted">
                    {l.group_name}
                  </td>
                  <td className="px-4 py-2.5">
                    <NaturePill nature={l.nature} />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <Net value={l.opening_net} />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <Net value={l.closing_net} />
                  </td>
                  {renderActions && (
                    <td
                      className="px-4 py-2 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {renderActions(l)}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-border align-top font-semibold">
              <td className="px-4 py-3" colSpan={3}>
                Total
                <span className="block text-[11.5px] font-normal text-muted">
                  All ledgers, {chart.data.fy_label}
                </span>
              </td>
              <td className="px-4 py-3 text-right" data-total="opening">
                <TotalPair
                  debit={chart.data.totals.opening_debit}
                  credit={chart.data.totals.opening_credit}
                />
              </td>
              <td className="px-4 py-3 text-right" data-total="closing">
                <TotalPair
                  debit={chart.data.totals.closing_debit}
                  credit={chart.data.totals.closing_credit}
                />
              </td>
              {renderActions && <td />}
            </tr>
          </tfoot>
        </table>
      </div>
    );

  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="Masters"
        title="Chart of accounts"
        aside={
          <>
            {years.data && years.data.length > 0 && (
              <FySelect
                years={years.data}
                value={fy || (chart.data?.fy_id ?? "")}
                onChange={setFy}
              />
            )}
            {headerActions}
          </>
        }
      >
        Ledgers of{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>, with
        opening and closing balances
        {chart.data ? ` for ${chart.data.fy_label}` : ""}.
      </BooksHeader>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Nature">
          {NATURE_CHIPS.map((c) => (
            <button
              key={c.value}
              type="button"
              onClick={() => setNature(c.value)}
              aria-pressed={nature === c.value}
              className={cn(
                "rounded-full border px-3 py-1 text-[13px] font-medium transition-colors",
                nature === c.value
                  ? "border-brand bg-brand-subtle text-brand-subtle-fg"
                  : "border-border bg-surface text-muted hover:text-fg"
              )}
            >
              {c.label}
            </button>
          ))}
        </div>
        <SearchBox
          value={query}
          onChange={setQuery}
          placeholder="Ledger or group…"
          label="Search ledgers"
        />
      </div>
      <Card>{body}</Card>
      <p className="text-[12.5px] text-muted">
        Click a ledger to open its statement.
      </p>
    </div>
  );
}

function TotalPair({ debit, credit }: { debit: string; credit: string }) {
  return (
    <span className="inline-flex flex-col items-end gap-0.5">
      <span>
        <Amount value={debit} side="dr" /> <span className="text-[11px] text-muted">Dr</span>
      </span>
      <span>
        <Amount value={credit} side="cr" /> <span className="text-[11px] text-muted">Cr</span>
      </span>
    </span>
  );
}
