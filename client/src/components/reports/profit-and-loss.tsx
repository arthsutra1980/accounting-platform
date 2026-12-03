"use client";

import Link from "next/link";
import { Fragment, useState } from "react";

import { TH, THEAD_ROW } from "@/components/masters/parts";
import type { ProfitAndLoss } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { statementHref } from "@/lib/masters";
import { money } from "@/lib/money";
import { useProfitAndLoss } from "@/lib/report-queries";
import { cn } from "@/lib/utils";

import { csvFilename, downloadCsv } from "./csv";
import { ExpandToggle } from "./expand-toggle";
import { magnitude } from "./figures";
import type { RangeParams } from "./params";
import { pnlLines, pnlRows } from "./pnl-lines";
import { ReportShell } from "./report-shell";
import { StockWarnings } from "./stock-warnings";

/**
 * Profit & Loss (R2), laid out vertically as in the mockup. Every figure,
 * subtotal and margin is the server's; the range lives in the URL.
 */
export function ProfitAndLossView({
  params,
  onChange,
}: {
  params: RangeParams;
  onChange: (next: RangeParams) => void;
}) {
  const { activeCompany } = useAuth();
  const report = useProfitAndLoss({
    fyId: params.fy,
    from: params.from,
    to: params.to,
  });
  return (
    <ReportShell
      title="Profit & Loss"
      what="the profit and loss"
      description={
        <>
          <b className="text-fg">{activeCompany?.name ?? "This company"}</b>,
          built only from posted balances and closing stock.
        </>
      }
      params={params}
      onChange={onChange}
      dates={[
        { key: "from", label: "From" },
        { key: "to", label: "To" },
      ]}
      report={report}
      onCsv={(data) =>
        downloadCsv(
          csvFilename("profit-and-loss", activeCompany?.name, data.from, data.to),
          pnlRows(data)
        )
      }
    >
      {(data) => (
        <>
          <StockWarnings
            notCounted={data.stock_not_counted}
            tracking={data.stock_tracking}
            closingStock={data.closing_stock}
          />
          <PnlTable data={data} />
        </>
      )}
    </ReportShell>
  );
}

function PnlTable({ data }: { data: ProfitAndLoss }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const td = "px-4 py-2.5";
  const num = cn(td, "tabular whitespace-nowrap text-right align-top");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]" aria-label="Profit and loss">
        <thead>
          <tr className={THEAD_ROW}>
            <th className={TH}>Particulars</th>
            <th className={cn(TH, "text-right")}>Amount</th>
          </tr>
        </thead>
        <tbody>
          {pnlLines(data).map((l) => (
            <Fragment key={l.key}>
              <tr
                data-line={l.key}
                className={cn(
                  "border-b border-line-soft",
                  l.total && "bg-surface-muted font-semibold",
                  l.loss && "text-danger-fg"
                )}
              >
                <td className={td}>
                  {l.ledgers.length > 0 ? (
                    <ExpandToggle
                      open={!!open[l.key]}
                      onToggle={() => setOpen((o) => ({ ...o, [l.key]: !o[l.key] }))}
                    >
                      {l.label}
                    </ExpandToggle>
                  ) : (
                    l.label
                  )}
                  {l.note && (
                    <span className="block text-[12px] font-normal text-muted">
                      {l.note}
                    </span>
                  )}
                </td>
                <td className={num}>
                  {l.loss ? magnitude(l.amount) : money(l.amount).formatted}
                </td>
              </tr>
              {open[l.key] &&
                l.ledgers.map((g) => (
                  <tr key={g.ledger_id} data-ledger={l.key} className="border-b border-line-soft">
                    <td className={cn(td, "pl-10")}>
                      <Link
                        href={statementHref(g.ledger_id, {
                          fy: data.fy_id,
                          from: data.from,
                          to: data.to,
                        })}
                        className="text-fg hover:text-brand"
                      >
                        {g.name}
                      </Link>
                    </td>
                    <td className={cn(num, "text-muted")}>{money(g.amount).formatted}</td>
                  </tr>
                ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
