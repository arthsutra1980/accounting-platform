"use client";

import { Download } from "lucide-react";

import { TH, THEAD_ROW } from "@/components/masters/parts";
import { buttonClasses } from "@/components/ui/button";
import { cellText, fmtMoney, type Col } from "@/lib/gst";
import { cn, formatDisplayDate } from "@/lib/utils";

export const DL_ATTR = "data-xlsx";

/** An Excel export: a plain GET link, so the browser sends the session cookie. */
export function XlsxLink({ href, label = "Excel" }: { href: string; label?: string }) {
  return (
    <a
      href={href}
      download
      data-xlsx
      className={buttonClasses("outline", "sm")}
    >
      <Download className="size-4" /> {label}
    </a>
  );
}

const date = (iso: string) => formatDisplayDate(iso) || iso;
const NUMERIC = new Set(["money", "num"]);

/** A titled table of rows by column, with an optional totals footer. */
export function GstTable({
  id,
  title,
  note,
  cols,
  rows,
  totals,
  empty = "Nothing in this period.",
}: {
  id: string;
  title: string;
  note?: React.ReactNode;
  cols: Col[];
  rows: Record<string, string | number | null | undefined>[];
  /** footer cells by column key */
  totals?: Record<string, string | undefined> | null;
  empty?: string;
}) {
  const td = "px-3 py-2";
  return (
    <section data-section={id} className="space-y-1.5">
      <h3 className="px-4 pt-4 text-[14px] font-semibold">
        {title}
        <span className="ml-2 text-[12px] font-normal text-muted">
          {rows.length} {rows.length === 1 ? "row" : "rows"}
        </span>
      </h3>
      {note && <p className="px-4 text-[12.5px] text-muted">{note}</p>}
      {rows.length === 0 ? (
        <p className="px-4 pb-4 text-[13px] text-muted">{empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]" aria-label={title}>
            <thead>
              <tr className={THEAD_ROW}>
                {cols.map((c) => (
                  <th
                    key={c.key}
                    className={cn(
                      TH,
                      "px-3 whitespace-nowrap",
                      NUMERIC.has(c.kind ?? "") && "text-right"
                    )}
                  >
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} data-row className="border-b border-line-soft">
                  {cols.map((c) => (
                    <td
                      key={c.key}
                      className={cn(
                        td,
                        NUMERIC.has(c.kind ?? "") &&
                          "tabular whitespace-nowrap text-right"
                      )}
                    >
                      {cellText(r[c.key], c.kind, date)}
                    </td>
                  ))}
                </tr>
              ))}
              {totals && (
                <tr data-totals className="bg-surface-muted font-semibold">
                  {cols.map((c, i) => (
                    <td
                      key={c.key}
                      className={cn(td, c.kind === "money" && "tabular whitespace-nowrap text-right")}
                    >
                      {i === 0 && !totals[c.key]
                        ? "Total"
                        : totals[c.key] !== undefined
                          ? fmtMoney(totals[c.key])
                          : ""}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
