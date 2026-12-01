import Link from "next/link";
import { Fragment } from "react";

import { Amount } from "@/components/books/amount";
import type { TrialBalance } from "@/lib/api/types";
import { groupByNature } from "@/lib/books";
import { statementHref } from "@/lib/masters";

/** The engine's trial balance, grouped by account nature; a row opens its statement. */
export function TrialBalanceTable({ report }: { report: TrialBalance }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]">
        <thead>
          <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
            <th className="px-4 py-3 font-semibold">Ledger</th>
            <th className="px-4 py-3 text-right font-semibold text-dr">
              Debit
            </th>
            <th className="px-4 py-3 text-right font-semibold text-cr">
              Credit
            </th>
          </tr>
        </thead>
        <tbody>
          {groupByNature(report.lines).map((group) => (
            <Fragment key={group.nature}>
              <tr className="border-b border-line-soft bg-surface-muted">
                <th
                  scope="rowgroup"
                  className="px-4 pb-1.5 pt-3 text-left font-mono text-[11px] font-semibold uppercase tracking-[0.07em] text-muted"
                >
                  {group.label}
                </th>
                <td className="px-4 pb-1.5 pt-3 text-right text-[12px] text-muted">
                  <Amount value={group.debit} />
                </td>
                <td className="px-4 pb-1.5 pt-3 text-right text-[12px] text-muted">
                  <Amount value={group.credit} />
                </td>
              </tr>
              {group.lines.map((line) => (
                <tr key={line.ledger_id} className="border-b border-line-soft">
                  <td className="px-4 py-2.5 pl-7 text-fg">
                    <Link
                      href={statementHref(line.ledger_id, { fy: report.fy_id })}
                      className="hover:text-brand hover:underline"
                    >
                      {line.name}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <Amount value={line.debit} side="dr" />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <Amount value={line.credit} side="cr" />
                  </td>
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 border-border font-semibold">
            <td className="px-4 py-3.5">Total</td>
            <td className="px-4 py-3.5 text-right">
              <Amount value={report.total_debit} side="dr" />
            </td>
            <td className="px-4 py-3.5 text-right">
              <Amount value={report.total_credit} side="cr" />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
