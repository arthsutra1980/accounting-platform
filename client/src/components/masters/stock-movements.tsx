"use client";

import Link from "next/link";
import { ArrowLeft, TriangleAlert } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { Button, buttonClasses } from "@/components/ui/button";
import type { StockMovements } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import { isNoYear, statementRefusal } from "@/lib/masters";
import { formatQty, formatValue, STOCK_HREF } from "@/lib/stock";
import { useStockMovements } from "@/lib/stock-queries";
import { cn, formatDisplayDate } from "@/lib/utils";

import { FySelect, NoYear, PILL, SELECT, TH, THEAD_ROW } from "./parts";

const show = (iso: string) => formatDisplayDate(iso) || iso;

/** The movements URL state (`/masters/stock/{id}?fy=&from=&to=`). */
export interface MovementParams {
  fy: string;
  from: string;
  to: string;
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;
export function readMovementParams(p: {
  get(key: string): string | null;
}): MovementParams {
  const date = (k: string) => {
    const v = p.get(k) ?? "";
    return ISO.test(v) ? v : "";
  };
  return { fy: p.get("fy") ?? "", from: date("from"), to: date("to") };
}

/**
 * Item movements (S7): opening, every posted in/out with its running balance,
 * closing — all the server's. Contra rows (cancel/reversal) are marked.
 */
export function StockMovementsView({
  itemId,
  params,
  onChange,
}: {
  itemId: string;
  params: MovementParams;
  onChange: (next: MovementParams) => void;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const movements = useStockMovements(itemId, {
    fyId: params.fy || null,
    from: params.from || null,
    to: params.to || null,
  });
  const set = (patch: Partial<MovementParams>) =>
    onChange({ ...params, ...patch });
  const data = movements.data;
  const fyValue = params.fy || (data?.fy_id ?? "");
  const year = years.data?.find((y) => y.id === fyValue);
  const noYear =
    (years.data && years.data.length === 0) || isNoYear(movements.error);
  const refusal = statementRefusal(movements.error);

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear) body = <NoYear what="yet, so there are no movements to show" />;
  else if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show these movements">
        {refusal}
      </EmptyPanel>
    );
  else if (movements.isError)
    body = <ErrorPanel what="the movements" onRetry={() => movements.refetch()} />;
  else if (movements.isLoading || !data) body = <TableSkeleton rows={6} />;
  else
    body = (
      <MovementsTable
        m={data}
        atYearStart={!!year && data.from === year.start_date}
      />
    );

  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="Masters"
        title={data ? data.item.name : "Item movements"}
        aside={
          <Link href={STOCK_HREF} className={buttonClasses("outline", "sm", "gap-1.5")}>
            <ArrowLeft className="size-4" /> Stock items
          </Link>
        }
      >
        Every posted purchase and sale of this item, with the running
        quantity{data ? ` in ${data.item.unit}` : ""}. Cancellations and
        reversals show as contra rows.
      </BooksHeader>

      <div className="flex flex-wrap items-end gap-2">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={fyValue}
            onChange={(fy) => set({ fy, from: "", to: "" })}
          />
        )}
        <label className="text-[12px] font-medium text-muted">
          From
          <input
            type="date"
            name="from"
            value={params.from || (data?.from ?? "")}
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
            value={params.to || (data?.to ?? "")}
            min={year?.start_date}
            max={year?.end_date}
            onChange={(e) => set({ to: e.target.value })}
            className={cn(SELECT, "ml-1.5 font-normal")}
          />
        </label>
        <Button variant="ghost" size="sm" onClick={() => set({ from: "", to: "" })}>
          Clear
        </Button>
      </div>

      <Card>{body}</Card>
    </div>
  );
}

function MovementsTable({
  m,
  atYearStart,
}: {
  m: StockMovements;
  atYearStart: boolean;
}) {
  const td = "px-4 py-2.5";
  const num = cn(td, "text-right tabular whitespace-nowrap");
  const qty = (v: string) => (/[1-9]/.test(v) ? formatQty(v) : "—");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]" aria-label="Movements">
        <thead>
          <tr className={THEAD_ROW}>
            <th className={TH}>Date</th>
            <th className={TH}>Voucher</th>
            <th className={TH}>Party</th>
            <th className={cn(TH, "text-right")}>In</th>
            <th className={cn(TH, "text-right")}>Out</th>
            <th className={cn(TH, "text-right")}>Value</th>
            <th className={cn(TH, "text-right")}>Balance qty</th>
          </tr>
        </thead>
        <tbody>
          <tr data-row="opening" className="border-b border-line-soft bg-surface-muted">
            <td className={cn(td, "whitespace-nowrap text-muted")}>{show(m.from)}</td>
            <td className={cn(td, "font-medium")} colSpan={5}>
              {atYearStart ? "Opening stock" : "Brought forward"}
            </td>
            <td className={cn(num, "font-medium")}>{formatQty(m.opening_qty)}</td>
          </tr>
          {m.rows.map((r, i) => (
            <tr
              key={`${r.voucher_id}-${i}`}
              data-row={r.is_contra ? "contra" : "entry"}
              className={cn(
                "border-b border-line-soft",
                r.is_contra && "text-muted"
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
                <span className="block text-[11.5px] text-muted">{r.voucher_type}</span>
                {r.is_contra && (
                  <span className={cn(PILL, "mt-0.5 bg-warning-bg text-warning-fg")}>
                    Contra
                  </span>
                )}
              </td>
              <td className={td}>{r.party || "—"}</td>
              <td className={num}>{qty(r.qty_in)}</td>
              <td className={num}>{qty(r.qty_out)}</td>
              <td className={num}>{formatValue(r.value)}</td>
              <td
                className={cn(
                  num,
                  "font-medium",
                  r.balance_qty.startsWith("-") && "text-danger-fg"
                )}
              >
                {formatQty(r.balance_qty)}
              </td>
            </tr>
          ))}
          {m.rows.length === 0 && (
            <tr>
              <td colSpan={7} className="px-4 py-4 text-[13px] text-muted">
                No movements in this range.
              </td>
            </tr>
          )}
        </tbody>
        <tfoot>
          <tr data-row="closing" className="border-t-2 border-border font-semibold">
            <td className={td} colSpan={6}>
              Closing — {show(m.to)}
            </td>
            <td
              className={cn(num, m.closing_qty.startsWith("-") && "text-danger-fg")}
            >
              {formatQty(m.closing_qty)} {m.item.unit}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
