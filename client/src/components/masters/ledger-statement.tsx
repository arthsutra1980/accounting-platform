"use client";

import Link from "next/link";
import { useState } from "react";
import { BookText, TriangleAlert } from "lucide-react";

import { Amount } from "@/components/books/amount";
import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { Button } from "@/components/ui/button";
import type { LedgerStatement, StatementRow } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import {
  useAccountGroups,
  useFinancialYears,
  useLedgers,
} from "@/lib/books-queries";
import {
  filterStatementRows,
  groupValue,
  isNoYear,
  statementPicker,
  statementRefusal,
  type StatementParams,
} from "@/lib/masters";
import { useLedgerStatement } from "@/lib/masters-queries";
import { cn, formatDisplayDate } from "@/lib/utils";

import { FySelect, Net, NoYear, PILL, SearchBox, SELECT, TH, THEAD_ROW } from "./parts";
import { SubgroupParties } from "./subgroup-parties";

const show = (iso: string) => formatDisplayDate(iso) || iso;

/**
 * Ledger statement (M7). Opening, running balance, totals and closing are the
 * server's; search only hides rows on screen. All filters live in the URL.
 */
export function LedgerStatementView({
  params,
  onChange,
}: {
  params: StatementParams;
  onChange: (next: StatementParams) => void;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const ledgers = useLedgers();
  const groups = useAccountGroups();
  const [query, setQuery] = useState("");
  const statement = useLedgerStatement(params.ledger || null, {
    fyId: params.fy || null,
    from: params.from || null,
    to: params.to || null,
  });
  const set = (patch: Partial<StatementParams>) =>
    onChange({ ...params, ...patch });

  const data = statement.data;
  const fyValue = params.fy || (data?.fy_id ?? "");
  const year = years.data?.find((y) => y.id === fyValue);
  const noYear =
    (years.data && years.data.length === 0) || isNoYear(statement.error);
  const refusal = statementRefusal(statement.error);
  const options = statementPicker(ledgers.data ?? [], groups.data ?? []);
  // the picker must hold an option for what the URL selects, listed or not
  const selected =
    params.ledger || (params.group ? groupValue(params.group) : "");
  const known = options.some((g) => g.options.some((o) => o.value === selected));
  let extra: React.ReactNode = null;
  if (selected && !known) {
    // a party or control ledger is shown under its sub-group's name
    const listed = ledgers.data?.find((l) => l.id === params.ledger);
    const name = params.ledger
      ? (listed?.name ?? data?.ledger.name ?? "This ledger")
      : (groups.data?.find((g) => g.id === params.group)?.name ?? "This group");
    const option = <option value={selected}>{name}</option>;
    extra = listed ? (
      <optgroup label={listed.group_name}>{option}</optgroup>
    ) : (
      option
    );
  }
  const pick = (value: string) => {
    if (!value.startsWith(groupValue("")))
      return set({ ledger: value, group: "" });
    setQuery(""); // an old search must not hide the next party's entries
    set({ group: value.slice(groupValue("").length), ledger: "" });
  };

  const picker = (
    <select
      aria-label="Ledger"
      name="ledger"
      value={selected}
      onChange={(e) => pick(e.target.value)}
      className={cn(SELECT, "max-w-[280px]")}
    >
      <option value="">Select a ledger…</option>
      {extra}
      {options.map((g) => (
        <optgroup key={g.label} label={g.label}>
          {g.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );

  if (params.group && !params.ledger)
    return (
      <SubgroupParties params={params} onChange={onChange} picker={picker} />
    );

  // set when this statement was opened from a sub-group's list
  const from = groups.data?.find((g) => g.id === params.group);

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear) body = <NoYear what="yet, so there is no statement to show" />;
  else if (!params.ledger)
    body = (
      <EmptyPanel icon={BookText} title="Pick a ledger">
        Choose a ledger above to see its entries and running balance.
      </EmptyPanel>
    );
  else if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show this statement">
        {refusal}
      </EmptyPanel>
    );
  else if (statement.isError)
    body = (
      <ErrorPanel what="the statement" onRetry={() => statement.refetch()} />
    );
  else if (statement.isLoading || !data) body = <TableSkeleton rows={8} />;
  else
    body = (
      <StatementTable
        statement={data}
        rows={filterStatementRows(data.rows, query)}
        query={query}
        atYearStart={!!year && data.from === year.start_date}
      />
    );

  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="Masters"
        title={data ? data.ledger.name : "Ledger"}
        aside={picker}
      >
        {from && (
          <button
            type="button"
            className="mb-1 block text-[13px] font-medium text-brand hover:underline"
            onClick={() => {
              setQuery("");
              set({ ledger: "" });
            }}
          >
            ← {from.name}
          </button>
        )}
        {data ? (
          <>
            {data.ledger.group_name} · {data.fy_label}. Running balance =
            opening + debits − credits, from posted entries.
          </>
        ) : (
          "Every posted voucher line on a ledger, with its running balance."
        )}
      </BooksHeader>

      <div className="flex flex-wrap items-end gap-2">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={fyValue}
            // dates belong to a year: a new year starts from its full range
            onChange={(fy) => set({ fy, from: "", to: "" })}
          />
        )}
        <label className="text-[12px] font-medium text-muted">
          From
          <input
            type="date"
            name="from"
            value={params.from}
            min={year?.start_date}
            max={year?.end_date}
            onChange={(e) => set({ from: e.target.value })}
            className={cn(SELECT, "ml-1.5 font-normal")}
          />
        </label>
        <label className="text-[12px] font-medium text-muted">
          To
          <input
            type="date"
            name="to"
            value={params.to}
            min={year?.start_date}
            max={year?.end_date}
            onChange={(e) => set({ to: e.target.value })}
            className={cn(SELECT, "ml-1.5 font-normal")}
          />
        </label>
        <SearchBox
          value={query}
          onChange={setQuery}
          placeholder="Voucher no, particulars or narration…"
          label="Search entries"
        />
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setQuery("");
            set({ from: "", to: "" });
          }}
        >
          Clear
        </Button>
      </div>

      <Card>{body}</Card>
    </div>
  );
}

function StatementTable({
  statement: s,
  rows,
  query,
  atYearStart,
}: {
  statement: LedgerStatement;
  rows: StatementRow[];
  query: string;
  atYearStart: boolean;
}) {
  const td = "px-4 py-2.5";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]">
        <thead>
          <tr className={THEAD_ROW}>
            <th className={TH}>Date</th>
            <th className={TH}>Voucher</th>
            <th className={TH}>Particulars</th>
            <th className={TH}>Narration</th>
            <th className={cn(TH, "text-right text-dr")}>Debit</th>
            <th className={cn(TH, "text-right text-cr")}>Credit</th>
            <th className={cn(TH, "text-right")}>Balance</th>
          </tr>
        </thead>
        <tbody>
          <tr data-row="opening" className="border-b border-line-soft bg-surface-muted">
            <td className={cn(td, "whitespace-nowrap text-muted")}>{show(s.from)}</td>
            <td className={td}>—</td>
            <td className={cn(td, "font-medium")} colSpan={2}>
              {atYearStart ? "Opening balance" : "Brought forward"}
            </td>
            <td className={td} />
            <td className={td} />
            <td className={cn(td, "text-right font-medium")}>
              <Net value={s.opening_net} />
            </td>
          </tr>
          {rows.map((r, i) => {
            const cancelled = r.voucher_status === "cancelled";
            return (
              <tr
                key={`${r.voucher_id}-${i}`}
                data-row="entry"
                className={cn(
                  "border-b border-line-soft",
                  cancelled && "text-muted opacity-70"
                )}
              >
                <td className={cn(td, "whitespace-nowrap text-muted")}>{show(r.date)}</td>
                <td className={cn(td, "whitespace-nowrap")}>
                  <Link
                    href={`/books/vouchers/${r.voucher_id}`}
                    className="font-mono text-[12.5px] font-medium text-fg hover:text-brand"
                  >
                    {r.voucher_number}
                  </Link>
                  <span className="block text-[11.5px] text-muted">
                    {r.voucher_type}
                  </span>
                  {cancelled && (
                    <span className={cn(PILL, "mt-0.5 bg-danger-bg text-danger-fg")}>
                      Cancelled
                    </span>
                  )}
                </td>
                <td className={td}>{r.particulars}</td>
                <td className={cn(td, "max-w-[36ch] text-[12.5px] text-muted")}>
                  {r.narration || "—"}
                </td>
                <td className={cn(td, "text-right")}>
                  <Amount value={r.debit} side="dr" />
                </td>
                <td className={cn(td, "text-right")}>
                  <Amount value={r.credit} side="cr" />
                </td>
                <td className={cn(td, "text-right")}>
                  <Net value={r.running_net} />
                </td>
              </tr>
            );
          })}
          {rows.length === 0 && (
            <tr>
              <td colSpan={7} className="px-4 py-4 text-[13px] text-muted">
                {query.trim()
                  ? `No entries in this range match “${query.trim()}”.`
                  : "No entries in this range."}
              </td>
            </tr>
          )}
        </tbody>
        <tfoot>
          <tr data-row="totals" className="border-t-2 border-border font-semibold">
            <td className={td} colSpan={4}>
              Total — {show(s.from)} to {show(s.to)}
            </td>
            <td className={cn(td, "text-right")}>
              <Amount value={s.total_debit} side="dr" />
            </td>
            <td className={cn(td, "text-right")}>
              <Amount value={s.total_credit} side="cr" />
            </td>
            <td className={td} />
          </tr>
          <tr data-row="closing" className="font-semibold">
            <td className={td} colSpan={6}>
              Closing balance ({s.ledger.group_name})
            </td>
            <td className={cn(td, "text-right")}>
              <Net value={s.closing_net} />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
